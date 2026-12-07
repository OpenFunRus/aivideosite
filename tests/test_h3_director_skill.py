import unittest
from app import assistant

class DirectorSkillTests(unittest.TestCase):
    def test_core_is_shared_by_chat_and_wand(self):
        for mode in (assistant.CHAT_SYSTEM, assistant._v2_wand_system()):
            prompt = assistant._director_system_prompt({"service_prompt": "Custom example"}, mode)
            self.assertIn("MINIMAX H3 DIRECTOR CORE", prompt)
            self.assertIn("Custom example", prompt)
            self.assertIn(mode, prompt)
            self.assertIn("SPEECH AND VOICES", prompt)

    def test_default_custom_instruction_is_not_duplicated(self):
        default = assistant._service_prompt()
        prompt = assistant._director_system_prompt({"service_prompt": default}, assistant.CHAT_SYSTEM)
        self.assertEqual(prompt.count(default), 1)

    def test_wand_source_preserves_multiline_text(self):
        source = "First scene.\n\nSecond scene.\n\nExact dialogue."
        prefix = "Перепиши только этот запрос для поля prompt раздела «Видео». Instructions.\n\n"
        for text in (source, prefix + source):
            self.assertEqual(assistant._wand_source_text([{"role": "user", "content": text}]), source)

if __name__ == "__main__":
    unittest.main()
