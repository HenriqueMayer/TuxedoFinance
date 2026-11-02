"""Keep every first-party Python package in the Docker build context.

``.dockerignore`` first excludes all files (``**``) and then allows the
application inputs one by one. A package folder without its two allow lines,
``!<package>/`` and ``!<package>/**``, is not in the image: the build then
fails at ``collectstatic``, or the server fails when it imports the package.
The check reads ``.dockerignore`` as text and does not run Docker.

SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""

from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]

# Top-level folders that are not application packages. The image takes only
# selected files from scripts/, and it takes no tests.
NOT_PACKAGES = frozenset({'scripts', 'tests'})


def discover_packages(root):
    """Return the top-level first-party packages of root, sorted.

    A package is a folder with ``__init__.py`` whose name is a Python
    identifier, so hidden folders and ``assistant-private`` are not packages.
    """
    return sorted(
        path.name for path in root.iterdir()
        if path.name.isidentifier() and path.name not in NOT_PACKAGES
        and (path / '__init__.py').is_file()
    )


def missing_packages(root):
    """Return the packages of root that do not have both allow lines in ``.dockerignore``."""
    lines = {line.strip() for line in (root / '.dockerignore').read_text(encoding='utf-8').splitlines()}
    return [
        package for package in discover_packages(root)
        if not {f'!{package}/', f'!{package}/**'} <= lines
    ]


class DockerContextTests(unittest.TestCase):
    def test_a_package_without_both_allow_lines_is_reported(self):
        with tempfile.TemporaryDirectory(prefix='tuxedo-docker-context-') as directory:
            root = Path(directory)
            for name in ('core', 'demo', 'ingestion', 'queries', 'scripts', 'not-a-package', 'static'):
                (root / name).mkdir()
                if name != 'static':
                    (root / name / '__init__.py').write_text('', encoding='utf-8')
            (root / '.dockerignore').write_text(
                '**\n!core/\n!core/**\n!queries/\n!queries/**\n# !demo/\n!demo/**\n!ingestion/\n',
                encoding='utf-8',
            )
            self.assertEqual(discover_packages(root), ['core', 'demo', 'ingestion', 'queries'])
            self.assertEqual(missing_packages(root), ['demo', 'ingestion'])

    def test_every_first_party_package_is_in_the_build_context(self):
        missing = missing_packages(ROOT)
        if missing:
            self.fail('Add these packages to .dockerignore as !<package>/ and !<package>/**: '
                      f'{missing}')


if __name__ == '__main__':
    unittest.main()
