"""Version autonome : aucun quota. Dans Phnx, ce module compte les questions de chaque membre."""


class QuotaError(Exception):
    pass


def take(user, feature, n=1, exempt=False):
    return None
