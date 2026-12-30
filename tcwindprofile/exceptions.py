# tcwindprofile/exceptions.py


class TCWindProfileWarning(UserWarning):
    """Warning for inputs that give a usable but questionable result.

    Raised, for example, when the wind profile rises above Vmaxmean outside
    Rmax, or when a predicted Rmax is capped. Silence them all with
        warnings.simplefilter('ignore', tcwindprofile.TCWindProfileWarning)
    """
