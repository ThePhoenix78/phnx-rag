"""Version autonome : aucun quota. Dans Phnx, ce module compte les questions de chaque membre."""


class QuotaError(Exception):
    pass


def check(user, feature, amount=1, exempt=False):
    return None


def limits(user):
    return {}, "off", ""


def record(user, feature, amount=1):
    return None


def take(user, feature, n=1, exempt=False):
    return None
