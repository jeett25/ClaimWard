"""Test package.

This file is required, not incidental: an installed dependency ships its own
top-level `tests` package in site-packages, and a regular package always takes
precedence over a namespace package whatever the sys.path order. Without
__init__.py here, `from tests.conftest import ...` resolves to that other
package instead of this one.
"""
