# Tables with the same name share contents, so tests can seed and mutate
# STATE_DB/CONFIG_DB rows that the daemon reads through its own Table objects.
_storage = {}


def reset():
    _storage.clear()


class Table:
    def __init__(self, db, table_name):
        self.db = db
        self.table_name = table_name
        self.mock_dict = _storage.setdefault(table_name, {})

    def set(self, key, fvs):
        self.mock_dict[key] = dict(fvs)

    def _del(self, key):
        self.mock_dict.pop(key, None)

    def get(self, key):
        if key in self.mock_dict:
            return [True, tuple(self.mock_dict[key].items())]
        return [False, ()]

    def getKeys(self):
        return list(self.mock_dict)


class Select:
    OBJECT = 0
    TIMEOUT = 1
    ERROR = 2

    def __init__(self):
        self.selectables = []

    def addSelectable(self, selectable):
        self.selectables.append(selectable)

    def select(self, timeout=-1):
        # Like swss::Select, unread notifications only become poppable once
        # select() reads them.
        for selectable in self.selectables:
            if selectable.read_data():
                return self.OBJECT, selectable
        return self.TIMEOUT, None


class SubscriberStateTable:
    def __init__(self, db, table_name):
        self.db = db
        self.table_name = table_name
        self.unread = []
        self.buffer = []
        # Max notifications one select() reads; None reads everything.
        self.read_limit = None

    def read_data(self):
        count = len(self.unread) if self.read_limit is None else self.read_limit
        self.buffer.extend(self.unread[:count])
        self.unread = self.unread[count:]
        return bool(self.buffer)

    def pop(self):
        if not self.buffer:
            return '', '', ()
        return self.buffer.pop(0)
