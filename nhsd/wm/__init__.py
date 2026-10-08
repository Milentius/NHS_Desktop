"""Window management: model (`record`), view (`window`), controller (`manager`), rules (`geometry`).

Deliberately imports nothing here: `nhsd.wm.manager` pulls in the widgets, and the shell imports the
manager. Keeping this package's `__init__` empty avoids an import cycle when P2 apps import the record
type (§2).
"""
