"""A refused value has a message in plain words, in the language of the request."""

from reports.tests.test_api import ReportsApiTestCase


class RefusedValueTests(ReportsApiTestCase):
    def refuse(self, body, language="pt-BR"):
        self.client.get("/api/session")  # Sets the CSRF cookie.
        response = self.client.post(
            "/api/plan/goals",
            data=body,
            content_type="application/json",
            headers={
                "Accept-Language": language,
                "X-CSRFToken": self.client.cookies["csrftoken"].value,
            },
        )
        self.assertEqual(response.status_code, 422, response.content)
        return response.json()["errors"]

    def test_an_extreme_value_is_explained_in_the_language_of_the_owner(self):
        body = {"name": "Meta", "target_amount": "9999999999999999", "target_date": "1000-01-01"}
        self.assertEqual(
            self.refuse(body),
            {
                "target_amount": ["Este valor é maior do que o aplicativo aceita."],
                "target_date": ["Este valor é menor do que o aplicativo aceita."],
            },
        )
        self.assertEqual(
            self.refuse(body, "en")["target_amount"],
            ["This value is larger than the application accepts."],
        )

    def test_a_missing_and_a_malformed_value_are_explained(self):
        errors = self.refuse({"target_amount": "muito"})
        self.assertEqual(errors["name"], ["Este campo é obrigatório."])
        self.assertEqual(errors["target_amount"], ["Este valor não é válido."])
