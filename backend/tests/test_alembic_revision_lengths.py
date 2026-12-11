import ast
import unittest
from pathlib import Path


class AlembicRevisionLengthTests(unittest.TestCase):
    def test_revision_identifiers_fit_alembic_version_column(self):
        versions_dir = Path(__file__).resolve().parents[1] / "alembic" / "versions"
        failures = []

        for migration in sorted(versions_dir.glob("*.py")):
            tree = ast.parse(migration.read_text(encoding="utf-8"), filename=str(migration))
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {target.id for target in targets if isinstance(target, ast.Name)}
                if not names.intersection({"revision", "down_revision"}):
                    continue
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    continue

                identifiers = value if isinstance(value, tuple) else (value,)
                for identifier in identifiers:
                    if isinstance(identifier, str) and len(identifier) > 32:
                        failures.append(
                            f"{migration.name}: {identifier!r} is {len(identifier)} characters"
                        )

        self.assertEqual(
            failures,
            [],
            "Alembic revision identifiers must fit alembic_version.version_num VARCHAR(32):\n"
            + "\n".join(failures),
        )


if __name__ == "__main__":
    unittest.main()
