import re
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

class CSharpAttributeGenerator:
    def __init__(self, repo_path: str):
        self.repo_path = Path(repo_path)

    def generate_diff(self, file_path: str, class_name: str, property_name: str, attribute: str) -> dict | None:
        """
        Reads the C# file, finds the target property in the given class,
        and generates a diff to insert `attribute` above the property.
        Returns a dict suitable for CodeDiffComponent.
        """
        full_path = self.repo_path / file_path
        if not full_path.exists():
            logger.warning(f"File not found: {full_path}")
            return None

        content = full_path.read_text(encoding="utf-8")
        lines = content.splitlines()

        # Regex to find the class
        class_regex = re.compile(r"class\s+" + re.escape(class_name) + r"\b")
        prop_regex = re.compile(r"public\s+[\w<>]+\s+" + re.escape(property_name) + r"\s*\{")

        in_class = False
        target_line_idx = -1
        indentation = ""

        for i, line in enumerate(lines):
            if class_regex.search(line):
                in_class = True
                continue

            if in_class and prop_regex.search(line):
                target_line_idx = i
                # Get indentation
                match = re.match(r"^(\s*)", line)
                if match:
                    indentation = match.group(1)
                break

        if target_line_idx == -1:
            logger.warning(f"Property {property_name} not found in class {class_name} in {file_path}")
            return None

        # Build context
        start_idx = max(0, target_line_idx - 3)
        end_idx = min(len(lines), target_line_idx + 3)

        context_before = "\n".join(lines[start_idx:target_line_idx])
        context_after = "\n".join(lines[target_line_idx:end_idx])

        return {
            "file": file_path,
            "line": target_line_idx + 1,  # 1-indexed
            "insert": f"{indentation}[{attribute}]",
            "context_before": context_before,
            "context_after": context_after,
            "class_name": class_name,
            "property_name": property_name,
        }

    def apply_diff(self, diff: dict) -> bool:
        full_path = self.repo_path / diff["file"]
        if not full_path.exists():
            return False
            
        lines = full_path.read_text(encoding="utf-8").splitlines()
        idx = diff["line"] - 1
        
        # Insert the attribute
        lines.insert(idx, diff["insert"])
        
        full_path.write_text("\n".join(lines), encoding="utf-8")
        return True
