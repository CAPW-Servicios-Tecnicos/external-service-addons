from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPartnerVals(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.company_id.l10_do_can_validate_rnc = True
        cls.path = "odoo.addons.l10n_do_rnc_validation.models.res_partner"

    def _create(self, answer, **vals):
        Partner = type(self.env["res.partner"])
        with (
            patch.object(Partner, "get_contact_data", return_value=answer),
            patch(self.path + ".rnc.check_dgii", return_value=None),
        ):
            return self.env["res.partner"].create(vals)

    def test_service_without_answer_keeps_typed_values(self):
        partner = self._create(
            {"status": "error", "data": []},
            name="Empresa sin servicio", vat="131188691", ref="REF-1", is_company=True)
        self.assertTrue(partner.is_company)
        self.assertEqual(partner.ref, "REF-1")

    def test_service_answer_fills_the_contact(self):
        partner = self._create(
            {"data": [{"business_name": "EMPRESA OFICIAL SRL", "tradename": "OFICIAL"}]},
            name="131188691", vat="131188691")
        self.assertTrue(partner.is_company)
        self.assertEqual((partner.name, partner.ref), ("EMPRESA OFICIAL SRL", "OFICIAL"))
