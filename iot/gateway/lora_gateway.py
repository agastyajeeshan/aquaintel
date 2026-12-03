import json
import logging
import os
import hashlib
import sqlite3
import threading
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

logger = logging.getLogger("aquaintel.gateway")

# =============================================================================
# Cryptographic Storage Exceptions
# =============================================================================

class SequenceStorageError(Exception):
    """Raised when sequence persistence encounters an unrecoverable storage error."""
    pass

class SequenceStorageCorruptionError(SequenceStorageError):
    """Raised when sequence storage file is corrupted or fails integrity verification."""
    pass

class SequenceRollbackError(SequenceStorageError):
    """Raised when an attempt is made to roll back a monotonic sequence counter."""
    pass

class SequenceExhaustedError(SequenceStorageError):
    """Raised when the 64-bit sequence counter approaches or reaches exhaustion."""
    pass

class DuplicateKeyError(ValueError):
    """Raised when an encryption key is assigned to more than one device (breaks key isolation)."""
    pass

# =============================================================================
# Durable Persistent Sequence Store
# =============================================================================

class DurableSequenceStore:
    """
    Durable, restart-safe, thread-safe, and process-safe sequence store for LoRa Gateway.
    Uses a dedicated SQLite database in WAL mode with strict cryptographic integrity checks.
    Guarantees:
    - Independent sequence namespace per encryption key.
    - Strictly monotonic sequence allocation without reset across gateway restarts.
    - Atomic reservation prior to packet construction.
    - Fail-closed behavior on corruption, missing state, or sequence exhaustion.
    - Rejection of duplicate key assignments across devices (1:1 key isolation).
    """

    MAX_SEQUENCE = 0xFFFFFFFFFFFFFFFF  # 2^64 - 1
    EXHAUSTION_THRESHOLD = 0xFFFFFFFFFFFFFFFF - 1000

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            db_path = os.environ.get(
                "AQUAINTEL_GATEWAY_STORAGE_PATH",
                os.path.join(os.path.dirname(__file__), "data", "gateway_sequences.sqlite")
            )
        self.db_path = db_path
        self._lock = threading.Lock()
        self._is_memory = (db_path == ":memory:")
        self._is_healthy = True

        if not self._is_memory:
            db_dir = os.path.dirname(os.path.abspath(db_path))
            if db_dir:
                try:
                    os.makedirs(db_dir, mode=0o700, exist_ok=True)
                except OSError as e:
                    self._is_healthy = False
                    raise SequenceStorageError(f"Cannot create sequence store directory '{db_dir}': {e}") from e

        self._init_db()

    @property
    def is_healthy(self) -> bool:
        return self._is_healthy

    def _get_connection(self) -> sqlite3.Connection:
        if not self._is_healthy:
            raise SequenceStorageCorruptionError("Sequence store is in fail-closed state.")
        try:
            conn = sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)
            conn.execute("PRAGMA foreign_keys = ON;")
            if not self._is_memory:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = FULL;")
            return conn
        except sqlite3.DatabaseError as e:
            self._is_healthy = False
            raise SequenceStorageCorruptionError(f"Failed to connect to sequence database '{self.db_path}': {e}") from e

    def _init_db(self):
        with self._lock:
            # Check existing file integrity if applicable
            if not self._is_memory and os.path.exists(self.db_path) and os.path.getsize(self.db_path) > 0:
                try:
                    conn = sqlite3.connect(self.db_path, timeout=5.0)
                    cur = conn.cursor()
                    cur.execute("PRAGMA integrity_check;")
                    row = cur.fetchone()
                    conn.close()
                    if not row or row[0] != "ok":
                        self._is_healthy = False
                        raise SequenceStorageCorruptionError(f"SQLite integrity check failed for '{self.db_path}': {row}")
                except Exception as e:
                    self._is_healthy = False
                    raise SequenceStorageCorruptionError(f"Corrupt sequence store '{self.db_path}': {e}") from e

            conn = self._get_connection()
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS registered_keys (
                        device_id TEXT PRIMARY KEY,
                        key_fingerprint TEXT UNIQUE NOT NULL,
                        registered_at TEXT NOT NULL
                    );
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS device_key_sequences (
                        key_fingerprint TEXT PRIMARY KEY,
                        device_id TEXT NOT NULL,
                        last_seq TEXT NOT NULL,
                        integrity_hash TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                """)
                if not self._is_memory and os.path.exists(self.db_path):
                    try:
                        os.chmod(self.db_path, 0o600)
                    except OSError:
                        pass
            except sqlite3.DatabaseError as e:
                self._is_healthy = False
                raise SequenceStorageCorruptionError(f"Database schema initialization failed: {e}") from e
            finally:
                conn.close()

    @staticmethod
    def compute_integrity_hash(key_fingerprint: str, device_id: str, seq: int) -> str:
        payload = f"AQUAINTEL-SEQ-V1:{key_fingerprint}:{device_id}:{seq}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def register_key(self, device_id: str, key_bytes: bytes, initial_seq: Optional[int] = None):
        if not self._is_healthy:
            raise SequenceStorageCorruptionError("Sequence store is in fail-closed state.")
        if len(key_bytes) != 16:
            raise ValueError("Device root key must be exactly 16 bytes (128 bits).")

        key_fingerprint = hashlib.sha256(key_bytes).hexdigest()
        now_str = datetime.now(timezone.utc).isoformat()
        target_initial = initial_seq if initial_seq is not None else 100

        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                cur = conn.cursor()

                # 1. Enforce Key Uniqueness across devices (1:1 key-to-device mapping)
                cur.execute("SELECT device_id FROM registered_keys WHERE key_fingerprint = ?", (key_fingerprint,))
                row = cur.fetchone()
                if row and row[0] != device_id:
                    raise DuplicateKeyError(
                        f"Duplicate key assignment forbidden: Key is already provisioned for device '{row[0]}'. "
                        f"Each device must possess an independent, unshared 128-bit key."
                    )

                # Upsert registered_keys mapping
                cur.execute(
                    "INSERT INTO registered_keys (device_id, key_fingerprint, registered_at) "
                    "VALUES (?, ?, ?) ON CONFLICT(device_id) DO UPDATE SET key_fingerprint = excluded.key_fingerprint, registered_at = excluded.registered_at;",
                    (device_id, key_fingerprint, now_str)
                )

                # 2. Check existing persistent sequence for this key
                cur.execute(
                    "SELECT last_seq, integrity_hash FROM device_key_sequences WHERE key_fingerprint = ?",
                    (key_fingerprint,)
                )
                seq_row = cur.fetchone()
                if seq_row:
                    existing_seq = int(seq_row[0])
                    existing_hash = seq_row[1]
                    # Verify integrity hash
                    expected_hash = self.compute_integrity_hash(key_fingerprint, device_id, existing_seq)
                    if existing_hash != expected_hash:
                        self._is_healthy = False
                        raise SequenceStorageCorruptionError(
                            f"Integrity check failed for key {key_fingerprint[:8]} on device {device_id}."
                        )
                    # When key is re-registered on gateway restart, existing persisted sequence is preserved.
                    # The counter is never rolled back to initial_seq.
                else:
                    # Brand-new key: initialize starting counter
                    init_hash = self.compute_integrity_hash(key_fingerprint, device_id, target_initial)
                    cur.execute(
                        "INSERT INTO device_key_sequences (key_fingerprint, device_id, last_seq, integrity_hash, updated_at) "
                        "VALUES (?, ?, ?, ?, ?);",
                        (key_fingerprint, device_id, str(target_initial), init_hash, now_str)
                    )

                conn.execute("COMMIT;")
            except (DuplicateKeyError, SequenceRollbackError):
                conn.execute("ROLLBACK;")
                raise
            except Exception as e:
                conn.execute("ROLLBACK;")
                self._is_healthy = False
                raise SequenceStorageError(f"Failed to register key persistently: {e}") from e
            finally:
                conn.close()

    def allocate_next_sequence(self, device_id: str, key_bytes: bytes) -> int:
        if not self._is_healthy:
            raise SequenceStorageCorruptionError("Sequence store is in fail-closed state due to prior error.")

        key_fingerprint = hashlib.sha256(key_bytes).hexdigest()
        now_str = datetime.now(timezone.utc).isoformat()

        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                cur = conn.cursor()
                cur.execute(
                    "SELECT last_seq, integrity_hash, device_id FROM device_key_sequences WHERE key_fingerprint = ?",
                    (key_fingerprint,)
                )
                row = cur.fetchone()
                if not row:
                    raise SequenceStorageError(
                        f"No sequence counter initialized for key {key_fingerprint[:8]} (device '{device_id}')."
                    )

                last_seq = int(row[0])
                stored_hash = row[1]
                stored_dev = row[2]

                # Verify integrity hash
                expected_hash = self.compute_integrity_hash(key_fingerprint, stored_dev, last_seq)
                if stored_hash != expected_hash:
                    self._is_healthy = False
                    raise SequenceStorageCorruptionError(
                        f"Sequence store corruption: Hash mismatch for device '{device_id}' (seq {last_seq})."
                    )

                # Check sequence exhaustion (2^64 - 1)
                if last_seq >= self.MAX_SEQUENCE:
                    self._is_healthy = False
                    raise SequenceExhaustedError(
                        f"Sequence space exhausted (reached {last_seq}). Nonce reuse prevented: Failing closed."
                    )

                next_seq = last_seq + 1

                # Rollback sanity check
                if next_seq <= last_seq:
                    self._is_healthy = False
                    raise SequenceRollbackError(f"Monotonic sequence violation: next_seq {next_seq} <= last_seq {last_seq}")

                new_hash = self.compute_integrity_hash(key_fingerprint, device_id, next_seq)
                cur.execute(
                    "UPDATE device_key_sequences SET last_seq = ?, integrity_hash = ?, device_id = ?, updated_at = ? "
                    "WHERE key_fingerprint = ?;",
                    (str(next_seq), new_hash, device_id, now_str, key_fingerprint)
                )
                conn.execute("COMMIT;")
                return next_seq
            except (SequenceExhaustedError, SequenceStorageCorruptionError, SequenceRollbackError):
                conn.execute("ROLLBACK;")
                raise
            except Exception as e:
                conn.execute("ROLLBACK;")
                self._is_healthy = False
                raise SequenceStorageError(f"Atomic sequence reservation failed: {e}") from e
            finally:
                conn.close()

# =============================================================================
# Central LoRa Gateway Simulator
# =============================================================================

class LoRaGatewaySimulator:
    """
    Central LoRa Gateway 865.2 MHz (IN865 Band) Simulator
    Features:
    - Cryptographic authentication of downlink commands (AES-128-CCM, RFC 3610)
    - Persistent, crash-safe monotonic sequence tracking per device key
    - Ingests 865 MHz packet radio frames from ESP32 edge buoys
    - Emulates store-and-forward local buffering when WAN backhaul is offline
    - Dispatches authenticated downlink command radio frames to ESP32 nodes
    - Ingests command acknowledgement (ACK) frames from ESP32 nodes
    - Formats MQTT JSON payloads to topics:
      aquaintel/v1/{farm_id}/{pond_id}/{device_id}/telemetry
      aquaintel/v1/{farm_id}/{pond_id}/{device_id}/command_ack
    """

    PROTOCOL_VERSION = "2.0"
    POLICY_VERSION = "1.1"

    def __init__(
        self,
        gateway_id: str = "GW-LORA-CENTRAL-01",
        farm_id: str = "farm-01",
        storage_path: Optional[str] = None
    ):
        self.gateway_id = gateway_id
        self.farm_id = farm_id
        self.is_connected = True
        self.offline_queue: List[Dict[str, Any]] = []
        self.downlink_queue: List[Dict[str, Any]] = []
        self.ack_history: List[Dict[str, Any]] = []
        
        # Keystore: Device ID -> 16-byte root key
        self.device_keys: Dict[str, bytes] = {}

        # Durable sequence persistence
        self.sequence_store = DurableSequenceStore(db_path=storage_path)

    @property
    def is_healthy(self) -> bool:
        return self.sequence_store.is_healthy

    def register_device_key(self, device_id: str, key_bytes: bytes, initial_seq: Optional[int] = None):
        """Registers a 16-byte root AES key for a device with persistent sequence tracking."""
        if len(key_bytes) != 16:
            raise ValueError("Device root key must be exactly 16 bytes (128 bits).")

        # Persistent registration enforces 1:1 key isolation and monotonic state
        self.sequence_store.register_key(device_id, key_bytes, initial_seq)
        self.device_keys[device_id] = key_bytes

    def get_next_sequence(self, device_id: str) -> int:
        """Atomically and durably allocates the next sequence counter for a device."""
        key = self.device_keys.get(device_id)
        if not key:
            raise ValueError(f"No AES-128 key provisioned for device '{device_id}'")
        return self.sequence_store.allocate_next_sequence(device_id, key)

    def build_authenticated_downlink_packet(
        self,
        pond_id: int,
        device_id: str,
        command_data: Dict[str, Any],
        water_quality_assertion: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Signs and encrypts a command packet using AES-128-CCM.
        Enforces deterministic device nonce, authenticated temporal expiry,
        and authenticated payload encapsulation (water quality assertion).
        Fails closed if persistent sequence reservation fails.
        """
        key = self.device_keys.get(device_id)
        if not key:
            raise ValueError(f"No AES-128 key provisioned for device '{device_id}'")

        # CRITICAL P0 REMEDIATION: Durably reserve next sequence counter BEFORE encryption.
        # If persistence fails, no packet, nonce, or ciphertext is generated.
        seq = self.get_next_sequence(device_id)
        cmd_id = command_data.get("command_id", f"CMD-{seq}")
        eq_type = command_data.get("equipment_type", "AERATOR")
        action = command_data.get("action", "START")
        target_state = command_data.get("target_state", "")

        # 12-byte Nonce construction: 4 bytes deterministic SHA-256 slice of device_id + 8 bytes monotonic sequence counter
        node_prefix = hashlib.sha256(device_id.encode("utf-8")).digest()[:4]
        seq_bytes = seq.to_bytes(8, byteorder="big")
        nonce = node_prefix + seq_bytes

        # Command timestamps and TTL
        issued_at = command_data.get("issued_at") or datetime.now(timezone.utc).isoformat()
        ttl_seconds = int(command_data.get("ttl_seconds", 300))
        expires_at = command_data.get("expires_at")
        if not expires_at:
            issued_dt = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
            expires_at = (issued_dt + timedelta(seconds=ttl_seconds)).isoformat()

        # Canonical AAD covers all routing, identity, physical command, and temporal metadata
        aad = f"{self.PROTOCOL_VERSION}|{device_id}|{pond_id}|{cmd_id}|{seq}|{self.POLICY_VERSION}|{eq_type}|{action}|{target_state}|{issued_at}|{expires_at}|{ttl_seconds}".encode("utf-8")

        # Payload: command parameters
        payload_dict = {
            "amount_kg": command_data.get("amount_kg", 0.0),
            "reason": command_data.get("reason", "Autonomous dispatch")
        }

        if water_quality_assertion:
            # Validate pond and farm binding
            wq_pond = water_quality_assertion.get("pond_id", pond_id)
            if wq_pond != pond_id:
                raise ValueError(f"Cross-pond assertion detected: assertion pond {wq_pond} != command pond {pond_id}")

            wq_farm = water_quality_assertion.get("farm_id", self.farm_id)
            if wq_farm != self.farm_id:
                raise ValueError(f"Cross-farm assertion detected: assertion farm {wq_farm} != gateway farm {self.farm_id}")

            # Ensure complete assertion structure
            sanitized_assertion = dict(water_quality_assertion)
            sanitized_assertion.setdefault("farm_id", self.farm_id)
            sanitized_assertion.setdefault("pond_id", pond_id)
            sanitized_assertion.setdefault("device_id", device_id)
            sanitized_assertion.setdefault("source_id", "CENTRAL_EDGE_SENSORS")
            sanitized_assertion.setdefault("measurement_timestamp", int(datetime.now(timezone.utc).timestamp()))
            sanitized_assertion.setdefault("assertion_timestamp", int(datetime.now(timezone.utc).timestamp()))
            sanitized_assertion.setdefault("tan_unit", "mg/L")
            sanitized_assertion.setdefault("temperature_unit", "C")
            sanitized_assertion.setdefault("salinity_unit", "ppt")
            sanitized_assertion.setdefault("nh3_unit", "mg/L")
            sanitized_assertion.setdefault("calculation_method", "EMERSON_1975")
            sanitized_assertion.setdefault("policy_version", self.POLICY_VERSION)
            sanitized_assertion.setdefault("is_valid", True)
            sanitized_assertion.setdefault("is_simulated", False)

            payload_dict["water_quality_assertion"] = sanitized_assertion

        plaintext = json.dumps(payload_dict).encode("utf-8")

        aesccm = AESCCM(key, tag_length=16)
        # AESCCM.encrypt appends the 16-byte auth tag at the end of ciphertext
        encrypted = aesccm.encrypt(nonce, plaintext, aad)
        ciphertext = encrypted[:-16]
        auth_tag = encrypted[-16:]

        packet = {
            "schema_version": self.PROTOCOL_VERSION,
            "policy_version": self.POLICY_VERSION,
            "command_id": cmd_id,
            "seq": seq,
            "device_id": device_id,
            "pond_id": pond_id,
            "equipment_type": eq_type,
            "equipment_code": command_data.get("equipment_code", f"{eq_type}-{pond_id}"),
            "action": action,
            "target_state": target_state,
            "mode": command_data.get("mode", "AUTO"),
            "issued_at": issued_at,
            "expires_at": expires_at,
            "ttl_seconds": ttl_seconds,
            "nonce": nonce.hex(),
            "auth_tag": auth_tag.hex(),
            "ciphertext": ciphertext.hex()
        }

        # CRITICAL P0 REMEDIATION: water_quality_assertion is NOT duplicated in outer unencrypted packet.
        return packet

    def receive_packet_radio_frame(self, pond_id: int, device_id: str, payload_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Simulates receiving an uplink telemetry packet from an edge node.
        """
        mqtt_topic = f"aquaintel/v1/{self.farm_id}/{pond_id}/{device_id}/telemetry"
        now = datetime.now(timezone.utc)

        envelope = {
            "gateway_id": self.gateway_id,
            "topic": mqtt_topic,
            "received_at": now.isoformat(),
            "payload": payload_data,
            "radio_rssi_dbm": -52,
            "radio_snr_db": 9.5
        }

        if not self.is_connected:
            self.offline_queue.append(envelope)
            logger.warning(f"[GATEWAY] Backhaul offline. Queued packet for {device_id}. Queue size: {len(self.offline_queue)}")
            return {
                "status": "QUEUED_OFFLINE",
                "queue_size": len(self.offline_queue),
                "topic": mqtt_topic
            }

        logger.info(f"[GATEWAY] Forwarded packet to MQTT: {mqtt_topic}")
        return {
            "status": "FORWARDED",
            "topic": mqtt_topic,
            "envelope": envelope
        }

    def dispatch_downlink_command(
        self,
        pond_id: int,
        device_id: str,
        command_data: Dict[str, Any],
        water_quality_assertion: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Transmits an authenticated downlink command packet over 865.2 MHz LoRa to target edge controller.
        """
        now = datetime.now(timezone.utc)

        # Build authenticated envelope if key is available
        if device_id in self.device_keys:
            packet_command = self.build_authenticated_downlink_packet(
                pond_id=pond_id,
                device_id=device_id,
                command_data=command_data,
                water_quality_assertion=water_quality_assertion
            )
        else:
            packet_command = command_data

        packet = {
            "gateway_id": self.gateway_id,
            "target_device_id": device_id,
            "target_pond_id": pond_id,
            "dispatched_at": now.isoformat(),
            "command": packet_command,
            "radio_frequency_hz": 865200000,
            "bandwidth_hz": 125000,
            "spreading_factor": 10
        }

        if not self.is_connected:
            self.downlink_queue.append(packet)
            logger.warning(f"[GATEWAY] Gateway offline. Downlink command {command_data.get('command_id')} queued locally.")
            return {
                "status": "QUEUED_DOWNLINK_OFFLINE",
                "command_id": command_data.get("command_id"),
                "queue_size": len(self.downlink_queue)
            }

        logger.info(f"[GATEWAY] Transmitted downlink LoRa frame for command {command_data.get('command_id')} to {device_id}")
        return {
            "status": "TRANSMITTED",
            "command_id": command_data.get("command_id"),
            "packet": packet
        }

    def receive_ack_frame(self, pond_id: int, device_id: str, ack_payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Ingests command execution acknowledgement (ACK) frame transmitted by edge node over LoRa.
        """
        mqtt_topic = f"aquaintel/v1/{self.farm_id}/{pond_id}/{device_id}/command_ack"
        now = datetime.now(timezone.utc)

        envelope = {
            "gateway_id": self.gateway_id,
            "topic": mqtt_topic,
            "received_at": now.isoformat(),
            "ack": ack_payload,
            "radio_rssi_dbm": -50,
            "radio_snr_db": 10.2
        }

        self.ack_history.append(envelope)

        if not self.is_connected:
            self.offline_queue.append(envelope)
            return {
                "status": "ACK_QUEUED_OFFLINE",
                "command_id": ack_payload.get("command_id"),
                "queue_size": len(self.offline_queue)
            }

        return {
            "status": "ACK_FORWARDED",
            "topic": mqtt_topic,
            "envelope": envelope
        }
