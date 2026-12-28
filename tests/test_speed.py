"""Speed-ups that must not change answers: pre-read prompts, the answer memory, and PDF text instead of page images."""
from pathlib import Path

from PIL import Image

from assistant.files import load_for_question
from assistant.workers import AskContext, context_prompt
from core.parsing import parse_number_list
from core.vision_client import VisionClient


class FakeResponse:
    status_code = 200

    def __init__(self, text: str = "yes"):
        self.text = text

    def json(self):
        return {"choices": [{"message": {"content": self.text}}], "usage": {}}


def recording_client(monkeypatch):
    sent: list[dict] = []
    client = VisionClient(base_url="http://127.0.0.1:9")
    monkeypatch.setattr(client, "_post", lambda payload, stream: sent.append(payload) or FakeResponse())
    monkeypatch.setattr(VisionClient, "_memory", type(VisionClient._memory)())
    return client, sent


def test_same_question_on_the_same_image_is_asked_once(monkeypatch):
    client, sent = recording_client(monkeypatch)
    image = Image.new("RGB", (60, 30), (10, 200, 10))
    first = client.ask([image], "Does it show 'OK'?", grammar='root ::= "yes" | "no"')
    second = client.ask([image], "Does it show 'OK'?", grammar='root ::= "yes" | "no"')
    assert len(sent) == 1 and first.text == second.text == "yes" and second.remembered
    client.ask([Image.new("RGB", (60, 30), (200, 10, 10))], "Does it show 'OK'?", grammar='root ::= "yes" | "no"')
    assert len(sent) == 2  # a different image is a different question


def test_pre_read_is_the_exact_start_of_the_question_request(monkeypatch):
    client, sent = recording_client(monkeypatch)
    image = Image.new("RGB", (60, 30), (10, 10, 200))
    client.prepare([image], "Look at this.")
    question = client._payload([image], "Look at this.", 768, True, 1600, follow_up="Question: what is it?")
    pre = sent[0]
    assert pre["max_tokens"] == 0 and pre["add_generation_prompt"] is False
    assert question["messages"][0] == pre["messages"][0]
    assert question["messages"][1] == {"role": "user", "content": "Question: what is it?"}


def test_earlier_turns_go_after_the_pre_read_part_and_before_the_new_question(monkeypatch):
    client, sent = recording_client(monkeypatch)
    image = Image.new("RGB", (60, 30), (10, 10, 200))
    client.prepare([image], "Look at this.")
    question = client._payload([image], "Look at this.", 768, True, 1600, follow_up="Question: and the second?",
                               history=[("Question: list the files", "a.txt and b.txt")])
    assert question["messages"][0] == sent[0]["messages"][0]
    assert question["messages"][1:] == [
        {"role": "user", "content": "Question: list the files"},
        {"role": "assistant", "content": "a.txt and b.txt"},
        {"role": "user", "content": "Question: and the second?"},
    ]


def test_context_prompt_has_no_question_so_it_can_be_pre_read():
    screen = context_prompt(AskContext(kind="screen", label="", images=[Image.new("RGB", (4, 4))]))
    doc = context_prompt(AskContext(kind="file", label="", note="Pages 1 to 2.", text="Total due: 42"))
    assert "Question" not in screen and "from the image." in screen and "Never guess" in screen
    assert doc.endswith("Total due: 42") and "Pages 1 to 2." in doc


def test_number_list_parser():
    assert parse_number_list("none", 5) == []
    assert parse_number_list("3 1 3", 5) == [1, 3]
    assert parse_number_list("6", 5) is None
    assert parse_number_list("cell 2", 5) is None


def _text_pdf(path: Path, pages: list[str]) -> None:
    """A minimal PDF whose pages carry real text (Helvetica), without any PDF library."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    kids = []
    for text in pages:
        stream = f"BT /F1 9 Tf 20 760 Td ({text}) Tj ET"
        content_id = len(objects) + 2
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
                       f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>")
        kids.append(f"{len(objects)} 0 R")
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>"
    body, offsets = "%PDF-1.4\n", []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{obj}\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(body.encode("latin-1"))


def test_a_pdf_with_text_is_sent_as_text_not_page_images(tmp_path: Path):
    pdf = tmp_path / "report.pdf"
    sentence = "Invoice total due is 42 euros and payment is expected within thirty days of the invoice date. "
    _text_pdf(pdf, [sentence * 3, sentence * 3])
    loaded = load_for_question([pdf])
    assert loaded.images == [] and loaded.thumbnail is not None
    assert "42 euros" in loaded.text and "[Page 2]" in loaded.text
    assert loaded.label == "Using: report.pdf (pages 1 to 2 of 2)"


def test_a_pdf_without_real_text_is_sent_as_page_images(tmp_path: Path):
    pdf = tmp_path / "scan.pdf"
    _text_pdf(pdf, ["p1", "p2"])
    loaded = load_for_question([pdf])
    assert loaded.text == "" and len(loaded.images) == 2
