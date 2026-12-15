import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, StreamObject

from backend.receiver import file_tools
from backend.receiver.file_tools import FileTools
from backend.receiver.storage import _FileStore


SESSION = "session_for_tests_123456"
OTHER_SESSION = "other_session_tests_123456"


def png_bytes(size=(40, 20), color=(20, 100, 210)):
    output = io.BytesIO()
    Image.new("RGB", size, color).save(output, format="PNG")
    return output.getvalue()


def pdf_bytes(widths):
    writer = PdfWriter()
    for width in widths:
        writer.add_blank_page(width=width, height=100)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def searchable_pdf_bytes(text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=100)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    resources = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    })
    page[NameObject("/Resources")] = resources
    stream = StreamObject()
    stream.set_data(f"BT /F1 12 Tf 10 50 Td ({text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def invoke(tool, *args):
    return json.loads(tool(*args))


class FileToolsTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.store = _FileStore(Path(self.tempdir.name))
        self.store_patch = patch.object(file_tools, "_STORE", self.store)
        self.store_patch.start()

    def tearDown(self):
        self.store_patch.stop()
        self.tempdir.cleanup()

    def upload(self, name, content):
        return self.store._register_input(SESSION, name, content)

    def test_count_words(self):
        self.assertEqual(FileTools.count_words("one two\nthree"), 3)
        self.assertEqual(FileTools.count_words("  \n\t"), 0)

    def test_image_conversion_and_inspection(self):
        source_id = self.upload("sample.png", png_bytes())
        inspected = invoke(FileTools.inspect_image, SESSION, source_id)
        self.assertTrue(inspected["success"])
        self.assertEqual(inspected["details"]["width"], 40)
        converted = invoke(FileTools.convert_image, SESSION, source_id, "webp")
        self.assertTrue(converted["success"], converted["message"])
        metadata, content = self.store._read_input(SESSION, converted["output_file_id"])
        self.assertEqual(metadata["mime_type"], "image/webp")
        with Image.open(io.BytesIO(content)) as image:
            self.assertEqual(image.format, "WEBP")

    def test_invalid_image(self):
        # The upload signature matches, but the payload is not a decodable PNG.
        file_id = self.upload("wrong.png", b"\x89PNG\r\n\x1a\ninvalid")
        result = invoke(FileTools.inspect_image, SESSION, file_id)
        self.assertFalse(result["success"])
        self.assertEqual(result["error_code"], "invalid_image")

    def test_compression_and_resize(self):
        source_id = self.upload("large.png", png_bytes((200, 100)))
        compressed = invoke(FileTools.compress_image, SESSION, source_id, 80)
        self.assertTrue(compressed["success"], compressed["message"])
        resized = invoke(FileTools.resize_image, SESSION, source_id, 50, 50, True)
        self.assertTrue(resized["success"], resized["message"])
        _, output = self.store._read_input(SESSION, resized["output_file_id"])
        with Image.open(io.BytesIO(output)) as image:
            self.assertEqual(image.size, (50, 25))

    def test_pdf_merge_order_and_split(self):
        first = self.upload("first.pdf", pdf_bytes([100]))
        second = self.upload("second.pdf", pdf_bytes([200]))
        merged = invoke(FileTools.merge_pdfs, SESSION, [first, second], "merged.pdf")
        self.assertTrue(merged["success"], merged["message"])
        _, content = self.store._read_input(SESSION, merged["output_file_id"])
        pages = PdfReader(io.BytesIO(content)).pages
        self.assertEqual([float(page.mediabox.width) for page in pages], [100, 200])
        split = invoke(FileTools.split_pdf, SESSION, merged["output_file_id"], 2, 2, "second-page.pdf")
        self.assertTrue(split["success"], split["message"])
        _, split_content = self.store._read_input(SESSION, split["output_file_id"])
        self.assertEqual(len(PdfReader(io.BytesIO(split_content)).pages), 1)

    def test_pdf_text_extraction(self):
        file_id = self.upload("searchable.pdf", searchable_pdf_bytes("Hello FilePilot"))
        result = invoke(FileTools.extract_pdf_text, SESSION, file_id)
        self.assertTrue(result["success"], result["message"])
        self.assertEqual(result["mime_type"], "text/plain")
        _, text = self.store._read_input(SESSION, result["output_file_id"])
        self.assertIn("Hello FilePilot", text.decode("utf-8"))

    def test_csv_json_and_formatting(self):
        csv_id = self.upload("people.csv", b"name,age\nAda,36\nLin,30\n")
        converted = invoke(FileTools.csv_to_json, SESSION, csv_id, "people.json")
        self.assertTrue(converted["success"], converted["message"])
        _, content = self.store._read_input(SESSION, converted["output_file_id"])
        self.assertEqual(json.loads(content), [{"name": "Ada", "age": "36"}, {"name": "Lin", "age": "30"}])

        source_json = self.upload("compact.json", b'{"b":2,"a":1}')
        formatted = invoke(FileTools.format_json, SESSION, source_json, "pretty.json")
        self.assertTrue(formatted["success"], formatted["message"])
        _, pretty = self.store._read_input(SESSION, formatted["output_file_id"])
        self.assertIn(b'\n  "b": 2', pretty)
        back = invoke(FileTools.json_to_csv, SESSION, converted["output_file_id"], "out.csv")
        self.assertTrue(back["success"], back["message"])
        _, csv_output = self.store._read_input(SESSION, back["output_file_id"])
        rows = list(csv.DictReader(io.StringIO(csv_output.decode())))
        self.assertEqual(rows, [{"name": "Ada", "age": "36"}, {"name": "Lin", "age": "30"}])

    def test_unsupported_input_and_missing_id(self):
        with self.assertRaises(ValueError):
            self.upload("script.exe", b"hello")
        missing = invoke(FileTools.inspect_image, SESSION, "file_00000000000000000000000000000000")
        self.assertFalse(missing["success"])
        self.assertEqual(missing["error_code"], "file_not_found")

    def test_cross_session_denial(self):
        file_id = self.upload("sample.png", png_bytes())
        result = invoke(FileTools.inspect_image, OTHER_SESSION, file_id)
        self.assertFalse(result["success"])
        self.assertEqual(result["error_code"], "access_denied")

    def test_cleanup_is_idempotent(self):
        file_id = self.upload("stale.txt", b"old")
        metadata_path = self.store.root / f"{file_id}.json"
        metadata = json.loads(metadata_path.read_text())
        metadata["created_at"] = 1
        metadata_path.write_text(json.dumps(metadata))
        self.assertEqual(self.store._cleanup_expired(max_age_seconds=1), 1)
        self.assertEqual(self.store._cleanup_expired(max_age_seconds=1), 0)


if __name__ == "__main__":
    unittest.main()
