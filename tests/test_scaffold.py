import os, unittest

class TestScaffold(unittest.TestCase):
    def test_contract_exists(self):
        self.assertTrue(os.path.exists("CONTRACT.md"))
    def test_license_exists(self):
        self.assertTrue(os.path.exists("LICENSE"))

if __name__ == "__main__":
    unittest.main()
