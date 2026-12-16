from aiogram.filters.callback_data import CallbackData


class ServiceCB(CallbackData, prefix="svc"):
    id: int


class DateCB(CallbackData, prefix="date"):
    service_id: int
    day: str


class TimeCB(CallbackData, prefix="time", sep="|"):
    # разделитель "|" вместо ":", потому что время содержит двоеточие ("10:00")
    service_id: int
    day: str
    time: str


class CancelCB(CallbackData, prefix="cancel"):
    appt_id: int


class NavCB(CallbackData, prefix="nav"):
    target: str
    arg: int = 0


class AdminCB(CallbackData, prefix="adm"):
    action: str
    appt_id: int = 0


class AdminSvcCB(CallbackData, prefix="asvc"):
    action: str
    service_id: int = 0


class SchedCB(CallbackData, prefix="sch"):
    action: str
    weekday: int
    value: int = 0
