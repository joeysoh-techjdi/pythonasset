"""The service layer: every read and write of the database.

Services take a ``Session``, raise the domain exceptions in ``assetapp.errors``,
and return ORM objects. The API and web layers turn those into responses.
"""
