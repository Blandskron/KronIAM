from django.test import TestCase
from django.urls import reverse


class DocumentationTests(TestCase):
    def test_home_redirects_to_swagger(self):
        response = self.client.get("/")
        self.assertRedirects(
            response,
            reverse("docs:swagger-ui"),
            fetch_redirect_response=False,
        )

    def test_schema_and_documentation_are_public(self):
        schema = self.client.get(reverse("docs:schema"))
        swagger = self.client.get(reverse("docs:swagger-ui"))
        redoc = self.client.get(reverse("docs:redoc"))

        self.assertEqual(schema.status_code, 200)
        self.assertEqual(swagger.status_code, 200)
        self.assertEqual(redoc.status_code, 200)
