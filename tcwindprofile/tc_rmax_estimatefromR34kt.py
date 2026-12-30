# tc_rmax_estimatefromR34kt.py

## Predict tropical cyclone Rmax from Vmax, R34kt, and latitude
### Source: Chavas D.R. and J. A.. Knaff (2022). A simple model for predicting the tropical cyclone radius of maximum wind from outer size. Wea. For., 37(5), pp.563-579
### https://doi.org/10.1175/WAF-D-21-0103.1

### 3 simple steps: Eq 3+4+7 from the paper
### Plus final bias adjustment: Eq. 8, which matters only for larger Rmax (see Fig 8 of paper). Since v2.2.0 it is
### applied by default and blended in linearly between 40 and 80 km (none below 40 km, full from 80 km), so that
### Rmax stays continuous and increasing; apply_bias_adj=False gives the unadjusted Eq. 3+4+7 value (= v2.1.3).

### Cite this code: Daniel Robert Chavas (2022). Code file for Rmax prediction model and relevant data used in the analyses (Chavas and Knaff 2022, Weather and Forecasting). (Version 1.1). Purdue University Research Repository. doi:10.4231/WMMS-XY76

import warnings

import numpy as np

from tcwindprofile.exceptions import TCWindProfileWarning

# Eq. 8 of CK22 is blended in linearly over this range of unadjusted Rmax [km]
BIAS_ADJ_BLEND_KM = (40.0, 80.0)
# The adjusted Rmax is capped at this fraction of R34ktmean (the profile needs Rmax well inside R34kt)
RMAX_MAX_FRACTION_OF_R34 = 0.9

def predict_Rmax_from_R34kt(
    VmaxNHC_ms: float,
    R34ktmean_km: float,
    lat: float,
    verbose: bool = False,
    apply_bias_adj: bool = True
) -> float:
    """
    # Predict Rmax (km) from NHC point‐max wind speed (m/s),
    # R34kt mean radius (km), and latitude (deg), using CK22.
    # verbose: if True, print a status message (default False: silent, so the function can be called in a loop)
    # apply_bias_adj: if True (default), apply the CK22 Eq. 8 bias adjustment, blended in linearly from
    #     no adjustment at 40 km to the full adjustment at 80 km (unadjusted Rmax). False returns the
    #     unadjusted value, as in v2.1.3 and earlier. The result is capped at 0.9*R34ktmean, with a
    #     TCWindProfileWarning, which only happens for storms near 34 kt with very large R34kt.
    # """
    
    R34ktmean_m = R34ktmean_km * 1000
    # Calculate M34kt (Eq 2 of CK22)
    omeg = 7.292e-5  # [s-1]
    fcor = 2 * omeg * np.sin(np.radians(np.abs(lat)))
    ms_kt = 0.5144444  # 1 kt = 0.514444 m/s
    V34kt = 34 * ms_kt  # [m/s]
    M34kt = R34ktmean_m * V34kt + 0.5 * np.abs(fcor) * R34ktmean_m**2
    
    # Define intermediate predictor
    halffcorR34kt_ms = 0.5 * fcor * R34ktmean_m
    
    # Estimate Mmax/M34kt (Eq 7 of CK22)
    # Model: Z = b*exp(beta_Vmax*(Vmax-V34kt)+beta_VfR*(Vmax-V34kt)*(0.5*f*R34kt))
    # Coefficients estimated from EBTK 2004-2020 (Eq 7 / Table 2 of CK22)
    coefs = {
        "b": 0.699,  # b
        "c": -0.00618,  # beta_Vmax
        "f": -0.00210  # beta_VfR
    }
    
    MmaxM34kt_predict = coefs["b"] * np.exp(
        coefs["c"] * (VmaxNHC_ms - V34kt) + coefs["f"] * (VmaxNHC_ms - V34kt) * halffcorR34kt_ms
    )
    
    # Solve for predicted Rmax (Mmax = Rmax*Vmax + 0.5*fcor*Rmax^2)
    # (Eq 3 of CK22)
    Mmax_predict = MmaxM34kt_predict * M34kt  # Mmax = MmaxM34kt * M34kt
    
    # (Eq 4 of CK22)
    Rmax_predict = (VmaxNHC_ms / fcor) * (
        np.sqrt(1 + (2 * fcor * Mmax_predict / (VmaxNHC_ms**2))) - 1
    )
    
    Rmax_predict_km = Rmax_predict / 1000
    # print("VmaxNHC_ms =", VmaxNHC_ms,'m/s')
    # print("R34ktmean_km =", R34ktmean_m/1000,'km =', R34ktmean_m/1000 / km_nautmi,'naut mi')
    # print('Rmax_predict_km=', Rmax_predict_km,'km =', Rmax_predict_nautmi,'naut mi')
    
    ## Final bias adjustment (Eq. 8 of CK22): Rmax_adj = (Rmax - 9.02)/0.76.
    ## It matters only for larger Rmax; for small Rmax the uncertainty is the same order as the value
    ## itself (and below 9 km Eq. 8 would even be negative). Switching it on at a threshold makes Rmax
    ## jump (60 -> 67 km at 60 km), so it is blended in: weight 0 at 40 km rising linearly to 1 at 80 km.
    ## Rmax_adj > Rmax for any Rmax > 37.6 km, so the result is continuous and still increases with Rmax.
    if apply_bias_adj:
        lo, hi = BIAS_ADJ_BLEND_KM
        weight = np.clip((Rmax_predict_km - lo) / (hi - lo), 0.0, 1.0)
        Rmax_predict_km_biasadj = (1/0.76)*(Rmax_predict_km-9.02)
        Rmax_predict_km = Rmax_predict_km + weight * (Rmax_predict_km_biasadj - Rmax_predict_km)

    ## Safeguard: the unadjusted value is always < R34kt (Mmax/M34kt < 0.699 when Vmax > 34 kt), but the
    ## adjustment can push it past R34kt for storms near 34 kt with a very large R34kt. The wind profile
    ## needs Rmax well inside R34kt, so cap it.
    Rmax_cap_km = RMAX_MAX_FRACTION_OF_R34 * R34ktmean_km
    if Rmax_predict_km > Rmax_cap_km:
        warnings.warn(f"predicted Rmax {Rmax_predict_km:.1f} km capped at {RMAX_MAX_FRACTION_OF_R34}*R34ktmean = "
                      f"{Rmax_cap_km:.1f} km", TCWindProfileWarning, stacklevel=2)
        Rmax_predict_km = Rmax_cap_km

    if verbose:
        print("Returning estimated radius of maximum wind [km]")
    return Rmax_predict_km
