"""Reading, checking, building and loading adapter files.

Nothing in this package imports or runs code from an adapter file, with one exception (FR-008):
``loading.py``, which runs only in the process of a run. The one build code (``build.py``) imports
nothing and runs no code of a project (FR-046, FR-064).
"""
