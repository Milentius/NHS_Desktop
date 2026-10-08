"""Built-in theme files (§6: themes are data, shipped as JSON, not Python objects).

This package exists so `nhsd/themes/*.json` travels with the package and is found by
`services/theme.py::builtin_themes_dir()`. Users never import it; dropping a file next to these
is how a theme is *installed*, and `~/.config/nhsd/themes/` is where they put their own (§6).
"""
