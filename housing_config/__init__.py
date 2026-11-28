import pymysql
from django.template.context import BaseContext

pymysql.install_as_MySQLdb()

# Python 3.14 + Django 5.1 compatibility patch for Context shallow copying
_orig_base_copy = BaseContext.__copy__

def _patched_base_copy(self):
    try:
        dup = object.__new__(self.__class__)
        dup.__dict__.update(self.__dict__)
        if hasattr(self, 'dicts'):
            dup.dicts = [d.copy() if hasattr(d, 'copy') else d for d in self.dicts]
        return dup
    except Exception:
        return self

BaseContext.__copy__ = _patched_base_copy
