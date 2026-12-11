"""Allow ``python -m arve`` without side effects on package import."""

from .cli import main

raise SystemExit(main())
