"""
AquaIntel — Water Chemistry & Aquatic Speciation Engine
Authoritative physicochemical equilibria calculations for Penaeus vannamei aquaculture.

Scientific References:
1. Emerson, K., Russo, R. C., Lund, R. E., & Thurston, R. V. (1975).
   Aqueous ammonia equilibrium calculations: effect of pH and temperature.
   Journal of the Fisheries Research Board of Canada, 32(12), 2379-2383.
2. Bower, C. E., & Bidwell, J. P. (1978).
   Ionization of ammonia in seawater: effects of temperature, pH, and salinity.
   Journal of the Fisheries Research Board of Canada, 35(7), 1012-1016.
3. Johansson, O., & Wedborg, M. (1980).
   The ammonia-ammonium equilibrium in seawater at temperatures between 5 and 25 °C.
   Journal of Solution Chemistry, 9(1), 37-44.
4. Whitfield, M. (1974).
   The hydrolysis of ammonium ions in sea water—a theoretical study.
   Journal of the Marine Biological Association of the United Kingdom, 54(4), 775-787.
5. U.S. Environmental Protection Agency (1989).
   Ambient Water Quality Criteria for Ammonia (Saltwater) - 1989. EPA-440/5-88-004.
6. Colt, J. (2012).
   Computation of Water Quality Parameters for Aquaculture and Fisheries (2nd ed.).
   Elsevier / Academic Press.
7. Bell, T. G., Johnson, M. T., Jickells, T. D., & Liss, P. S. (2007).
   Ammonia/ammonium dissociation coefficient in seawater: A significant numerical correction.
   Environmental Chemistry, 4(3), 183-186.

Unit Definitions:
- TAN (Total Ammonia Nitrogen): Total ammonia dissolved in water ([NH4+] + [NH3]),
  measured and reported in mg/L as nitrogen (mg/L TAN-N or mg/L NH3-N).
- NH3-N (Un-ionized Ammonia Nitrogen): The toxic, un-ionized fraction of TAN,
  expressed in mg/L as nitrogen.
- Molecular NH3: Molecular un-ionized ammonia = NH3-N * (17.031 / 14.007) = NH3-N * 1.2159.
  Standard aquaculture thresholds in AquaIntel are calibrated to NH3-N (mg/L).
"""

import math
from typing import Dict, Any, Optional

# Validated physical ranges for aquaculture water
TEMP_MIN_C = 0.0
TEMP_MAX_C = 45.0
PH_MIN = 4.0
PH_MAX = 11.0
SALINITY_MIN_PPT = 0.0
SALINITY_MAX_PPT = 50.0
TAN_MIN_MG_L = 0.0
TAN_MAX_MG_L = 50.0

# Biological risk thresholds for Litopenaeus vannamei (mg/L NH3-N)
AMMONIA_NORMAL_THRESHOLD = 0.025
AMMONIA_CRITICAL_THRESHOLD = 0.050


def calculate_pka(temp_c: float, salinity_ppt: float = 0.0) -> float:
    """
    Calculates the stoichiometric acid dissociation constant (pKa) of ammonium ion
    in water as a function of temperature and salinity.

    Formula:
      T_K = temp_c + 273.15
      pKa0 = (2729.92 / T_K) + 0.09018   [Emerson et al., 1975]

      For saline water (salinity > 0.0 ppt):
        Ionic strength I = (19.9273 * S) / (1000.0 - 1.005109 * S)  [Whitfield, 1974]
        delta_pKa = (0.1552 - 0.0003142 * temp_c) * I  [EPA, 1989; Bower & Bidwell, 1978]
        pKa = pKa0 + delta_pKa
    """
    temp_k = temp_c + 273.15
    pka0 = (2729.92 / temp_k) + 0.09018
    if salinity_ppt <= 0.0:
        return pka0
    # Molal ionic strength from practical salinity
    ionic_strength = (19.9273 * salinity_ppt) / (1000.0 - 1.005109 * salinity_ppt)
    delta_pka = (0.1552 - 0.0003142 * temp_c) * ionic_strength
    return pka0 + delta_pka


def calculate_nh3_fraction(ph: float, temp_c: float, salinity_ppt: float = 0.0) -> float:
    """
    Calculates the un-ionized ammonia fraction f = [NH3] / [TAN].
    
    Formula:
      f = 1.0 / (10^(pKa - pH) + 1.0)
    """
    pka = calculate_pka(temp_c, salinity_ppt)
    return 1.0 / (10.0 ** (pka - ph) + 1.0)


def calculate_unionized_nh3(
    tan_mg_l: Optional[float],
    ph: Optional[float],
    temp_c: Optional[float],
    salinity_ppt: Optional[float] = 0.0,
    decimals: int = 4
) -> Optional[float]:
    """
    Authoritative single calculation for toxic un-ionized ammonia (NH3-N in mg/L).

    Returns:
      float: Calculated un-ionized ammonia concentration (mg/L NH3-N) rounded to `decimals`.
      0.0: If tan_mg_l == 0.0.
      None: If any essential input is missing (None), invalid (NaN, Inf, negative TAN),
            or outside validated physical bounds.
    """
    # 1. Missing or non-numeric check
    if tan_mg_l is None or ph is None or temp_c is None:
        return None

    try:
        tan = float(tan_mg_l)
        ph_val = float(ph)
        temp = float(temp_c)
        sal = float(salinity_ppt) if salinity_ppt is not None else 0.0
    except (ValueError, TypeError):
        return None

    # 2. NaN / Infinite check
    if any(math.isnan(v) or math.isinf(v) for v in (tan, ph_val, temp, sal)):
        return None

    # 3. Non-negative TAN check
    if tan < 0.0:
        return None

    # 4. Zero TAN edge case
    if tan == 0.0:
        return 0.0

    # 5. Physical bounds validation
    if not (TEMP_MIN_C <= temp <= TEMP_MAX_C):
        return None
    if not (PH_MIN <= ph_val <= PH_MAX):
        return None
    if sal < SALINITY_MIN_PPT or sal > SALINITY_MAX_PPT:
        return None
    if tan > TAN_MAX_MG_L:
        return None

    # 6. Authoritative equilibrium calculation
    frac = calculate_nh3_fraction(ph=ph_val, temp_c=temp, salinity_ppt=sal)
    nh3_conc = tan * frac
    return round(nh3_conc, decimals)


def classify_ammonia_risk(nh3_mg_l: Optional[float]) -> str:
    """
    Classifies biological toxicity risk level for Litopenaeus vannamei based on
    un-ionized ammonia concentration (mg/L NH3-N).
    """
    if nh3_mg_l is None:
        return "UNKNOWN"
    if nh3_mg_l > AMMONIA_CRITICAL_THRESHOLD:
        return "CRITICAL"
    if nh3_mg_l > AMMONIA_NORMAL_THRESHOLD:
        return "WARNING"
    return "NORMAL"


def calculate_ammonia_speciation(
    tan_mg_l: Optional[float],
    ph: Optional[float],
    temp_c: Optional[float],
    salinity_ppt: Optional[float] = 0.0
) -> Dict[str, Any]:
    """
    Comprehensive ammonia speciation analysis returning full thermodynamic context,
    dissociation parameters, fraction, concentrations, and data validation metadata.
    """
    nh3_val = calculate_unionized_nh3(
        tan_mg_l=tan_mg_l,
        ph=ph,
        temp_c=temp_c,
        salinity_ppt=salinity_ppt
    )

    if nh3_val is None:
        missing_reasons = []
        if tan_mg_l is None:
            missing_reasons.append("TAN missing")
        elif tan_mg_l < 0.0:
            missing_reasons.append("TAN negative")
        if ph is None:
            missing_reasons.append("pH missing")
        elif ph < PH_MIN or ph > PH_MAX:
            missing_reasons.append(f"pH out of range [{PH_MIN}, {PH_MAX}]")
        if temp_c is None:
            missing_reasons.append("Temperature missing")
        elif temp_c < TEMP_MIN_C or temp_c > TEMP_MAX_C:
            missing_reasons.append(f"Temperature out of range [{TEMP_MIN_C}, {TEMP_MAX_C}]")

        return {
            "status": "UNAVAILABLE",
            "tan_mg_l": tan_mg_l,
            "unionized_nh3_mg_l": None,
            "ionized_nh4_mg_l": None,
            "fraction_nh3": None,
            "pka": None,
            "temperature_c": temp_c,
            "ph": ph,
            "salinity_ppt": salinity_ppt,
            "unit": "mg/L NH3-N",
            "toxicity_classification": "UNKNOWN",
            "validation_error": "; ".join(missing_reasons) if missing_reasons else "Invalid inputs (NaN or Inf)"
        }

    sal = max(0.0, float(salinity_ppt)) if salinity_ppt is not None else 0.0
    pka = calculate_pka(float(temp_c), sal)
    frac = calculate_nh3_fraction(float(ph), float(temp_c), sal)
    tan_val = float(tan_mg_l)
    nh4_val = round(max(0.0, tan_val - nh3_val), 4)

    return {
        "status": "VALID",
        "tan_mg_l": tan_val,
        "unionized_nh3_mg_l": nh3_val,
        "ionized_nh4_mg_l": nh4_val,
        "fraction_nh3": round(frac, 6),
        "pka": round(pka, 4),
        "temperature_c": float(temp_c),
        "ph": float(ph),
        "salinity_ppt": sal,
        "unit": "mg/L NH3-N",
        "toxicity_classification": classify_ammonia_risk(nh3_val),
        "formula": "Emerson (1975) / Whitfield (1974) / Bower & Bidwell (1978)"
    }
