import unittest

from elastic import ElasticClient
from workflow_form import input_block, read_value
from workflow_picker import wants_picker

SPECS = {s["name"]: s for s in ElasticClient.extract_inputs({"definition": {"inputs": {
    "properties": {
        "size": {"type": "integer", "enum": [1, 5, 10], "default": 5},
        "flag": {"type": "boolean", "default": False},
        "ports": {"type": "array", "items": {"type": "integer"}, "default": [80, 443]},
        "meta": {"type": "object", "default": {"team": "ops"}},
        "long": {"type": "string", "enum": ["x" * 200, "y"]},
        "many": {"type": "integer", "enum": list(range(150)), "default": 7},
    }, "required": ["size"]}}})}


def pick(block, index):
    return {"type": "static_select", "selected_option": block["element"]["options"][index]}


class FormTest(unittest.TestCase):
    def test_select_keeps_type_and_default(self):
        size = input_block(SPECS["size"])
        self.assertEqual(size["element"]["initial_option"]["text"]["text"], "5")
        self.assertEqual(read_value(SPECS["size"], pick(size, 2)), 10)
        self.assertFalse(size["optional"])
        flag = input_block(SPECS["flag"])
        self.assertEqual(flag["element"]["initial_option"]["text"]["text"], "false")
        self.assertIs(read_value(SPECS["flag"], pick(flag, 0)), True)
        self.assertIsNone(read_value(SPECS["flag"], {"type": "static_select", "selected_option": None}))

    def test_slack_limits(self):
        long = input_block(SPECS["long"])
        self.assertTrue(all(len(o["value"]) <= 150 and len(o["text"]["text"]) <= 75 for o in long["element"]["options"]))
        self.assertEqual(read_value(SPECS["long"], pick(long, 0)), "x" * 200)
        many = input_block(SPECS["many"])
        self.assertEqual(many["element"]["type"], "plain_text_input")
        self.assertEqual(read_value(SPECS["many"], {"type": "plain_text_input", "value": "149"}), 149)

    def test_text_round_trip(self):
        for name, value in [("ports", [80, 443]), ("meta", {"team": "ops"})]:
            initial = input_block(SPECS[name])["element"]["initial_value"]
            self.assertEqual(read_value(SPECS[name], {"type": "plain_text_input", "value": initial}), value)
        self.assertIsNone(read_value(SPECS["ports"], {"type": "plain_text_input", "value": None}))

    def test_changed_options_are_rejected(self):
        old = pick(input_block(SPECS["size"]), 2)
        with self.assertRaises(ValueError):
            read_value({**SPECS["size"], "options": [1, 5, 100]}, old)

    def test_routing(self):
        for text in ["workflow", "Workflows?", "워크플로우 목록 보여줘", "워크플로 실행해줘", "run workflow", "워크플로우를 열어줘"]:
            self.assertTrue(wants_picker(text), text)
        for text in ["", "어제 실패한 workflow 원인 알려줘", "워크플로우 만드는 법", "5xx 추이 보여줘"]:
            self.assertFalse(wants_picker(text), text)
