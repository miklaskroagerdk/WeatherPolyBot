def f_to_c(f: float) -> float:
    return (f - 32) * 5 / 9


def c_to_f(c: float) -> float:
    return c * 9 / 5 + 32


def kph_to_mph(kph: float) -> float:
    return kph * 0.621371


def mph_to_kph(mph: float) -> float:
    return mph / 0.621371
