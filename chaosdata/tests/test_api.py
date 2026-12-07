from django.test import TestCase

from chaosdata.models import ChaosDataset, ChaosDocument


class ChaosdataApiTests(TestCase):

    @classmethod
    def setUpTestData(cls) -> None:
        cls.dataset = ChaosDataset.objects.create(slug="drift", source_format="tar")
        ChaosDocument.objects.bulk_create([
            ChaosDocument(dataset=cls.dataset, identifier=f"doc-{index:02d}", data={"index": index})
            for index in range(30)
        ])

    def test_first_page_with_default_page_size(self) -> None:
        response = self.client.get("/chaosdata/drift/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["dataset"], "drift")
        self.assertEqual(data["count"], 30)
        self.assertEqual(data["page"], 1)
        self.assertEqual(data["page_size"], 25)
        self.assertEqual(data["num_pages"], 2)
        self.assertEqual(data["next_page"], 2)
        self.assertIsNone(data["previous_page"])
        self.assertEqual(len(data["results"]), 25)
        self.assertEqual(data["results"][0], {
            "id": "doc-00",
            "url": "/chaosdata/drift/doc-00/",
            "data": {"index": 0},
        })

    def test_pages_with_page_size(self) -> None:
        response = self.client.get("/chaosdata/drift/", {"page": 2, "page_size": 10})
        data = response.json()
        self.assertEqual(data["num_pages"], 3)
        self.assertEqual(data["next_page"], 3)
        self.assertEqual(data["previous_page"], 1)
        self.assertEqual([result["id"] for result in data["results"]], [f"doc-{index:02d}" for index in range(10, 20)])

        data = self.client.get("/chaosdata/drift/", {"page": 3, "page_size": 10}).json()
        self.assertIsNone(data["next_page"])
        self.assertEqual(len(data["results"]), 10)

    def test_invalid_pages(self) -> None:
        self.assertEqual(self.client.get("/chaosdata/drift/", {"page": 3}).status_code, 404)
        self.assertEqual(self.client.get("/chaosdata/drift/", {"page": 0}).status_code, 422)
        self.assertEqual(self.client.get("/chaosdata/drift/", {"page": "one"}).status_code, 422)
        self.assertEqual(self.client.get("/chaosdata/drift/", {"page_size": 101}).status_code, 422)
        self.assertEqual(self.client.get("/chaosdata/unknown/").status_code, 404)

    def test_empty_dataset(self) -> None:
        ChaosDataset.objects.create(slug="empty", source_format="tar")
        data = self.client.get("/chaosdata/empty/").json()
        self.assertEqual(data["count"], 0)
        self.assertEqual(data["results"], [])
        self.assertIsNone(data["next_page"])

    def test_document(self) -> None:
        response = self.client.get("/chaosdata/drift/doc-07/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"id": "doc-07", "dataset": "drift", "data": {"index": 7}})
        self.assertEqual(self.client.get("/chaosdata/drift/doc-99/").status_code, 404)
        self.assertEqual(self.client.get("/chaosdata/unknown/doc-07/").status_code, 404)
