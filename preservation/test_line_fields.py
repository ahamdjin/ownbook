"""A grouped or repeated item field must not overwrite another line or the header."""

from unittest import TestCase
from preservation.fields import line_values


class LineFields(TestCase):
    def test_repeated_and_nested_source_fields(self):
        lines = [
            {"DetailType": "DescriptionOnly"},
            {
                "CustomField": [
                    {"DefinitionId": "1", "Name": "Serial", "StringValue": "0009"}
                ]
            },
            {
                "GroupLineDetail": {
                    "Line": [
                        {
                            "CustomFields": {
                                "CustomField": [
                                    {
                                        "DefinitionId": "1",
                                        "Name": "Serial",
                                        "NumberValue": 0,
                                    }
                                ]
                            }
                        },
                        {
                            "CustomField": [
                                {
                                    "DefinitionId": "1",
                                    "Name": "Serial",
                                    "BooleanValue": False,
                                }
                            ]
                        },
                    ]
                }
            },
            {
                "CustomField": [
                    {"DefinitionId": 2, "StringValue": ""},
                    {"StringValue": None},
                    {"Name": "Zone", "FutureValue": {"name": "North"}},
                ]
            },
        ]
        rows = line_values(lines)
        self.assertEqual(
            [(r["label"], r["value"]) for r in rows],
            [
                ("Line 2 · Serial", "0009"),
                ("Line 3.1 · Serial", "0"),
                ("Line 3.2 · Serial", "false"),
                ("Line 4 · Field 2", "Empty text"),
                ("Line 4 · Unnamed field", "Null"),
                ("Line 4 · Zone", '{"name": "North"}'),
            ],
        )
        self.assertEqual(
            rows[1]["pointer"],
            "/Line/2/GroupLineDetail/Line/0/CustomFields/CustomField/0",
        )
        self.assertTrue(all(not f["print"] for f in rows))
