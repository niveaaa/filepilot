"""Minimal FilePilot Receiver proof of concept."""


class FileTools:
    """Small, stateless file utility surface for GraftCode."""

    @staticmethod
    def count_words(text: str) -> int:
        """Return the number of whitespace-separated words in text."""
        return len(text.split())
