import json
import logging
import requests

from odoo import models, api, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

try:
    from stdnum.do import rnc, cedula
except (ImportError, IOError) as err:
    _logger.debug(err)


class ResPartner(models.Model):
    _inherit = "res.partner"
    _rec_names_search = ['name', 'vat']

    @api.model
    def get_contact_data(self, vat):
        """
        Gets contact fiscal data from external service.

        :param vat: string representation of contact tax id
        :return: json object containing contact fiscal data
        Eg:
        {
            "status": "success",
            "data": [
                {
                    "sector": "LOS RESTAURADORES",
                    "street_number": "18",
                    "street": "4",
                    "economic_activity": "VENTA DE SOFTWARE",
                    "phone": "9393231",
                    "tradename": "INDEXA",
                    "state": "ACTIVO",
                    "business_name": "INDEXA SRL",
                    "rnc": "131793916",
                    "payment_regime": "NORMAL",
                    "constitution_date": "2018-07-20"
                }
            ]
        }
        """
        if vat and vat.isdigit():
            try:
                _logger.info(
                    "Starting contact fiscal data request "
                    "of res.partner vat: %s" % vat
                )
                api_url = (
                    self.env["ir.config_parameter"]
                    .sudo()
                    .get_str("rnc.indexa.api.url")
                )
                token = (
                    self.env["ir.config_parameter"]
                    .sudo()
                    .get_str("rnc.indexa.api.token")
                )
                response = requests.get(
                    api_url, {"rnc": vat}, headers={"x-access-token": token}
                )
            except requests.exceptions.ConnectionError as e:
                _logger.warning("API requests return the following " "error %s" % e)
                return {"status": "error", "data": []}
            try:
                return json.loads(response.text)
            except TypeError:
                _logger.warning(_("No serializable data from API response"))
        return False

    @api.model
    def validate_rnc_cedula(self, number):

        company_id = self.env.user.company_id

        if (
            number
            and str(number).isdigit()
            and len(number) in (9, 11)
            and company_id.l10_do_can_validate_rnc
        ):
            result, dgii_vals = {}, False
            model = self.env.context.get("model")

            if model == "res.partner" and self:
                self_id = [self.id, self.parent_id.id]
            else:
                self_id = [company_id.id]

            # Considering multi-company scenarios
            domain = [
                ("vat", "=", number),
                ("id", "not in", self_id),
                ("parent_id", "=", False),
            ]
            if self.sudo().env.ref("base.res_partner_rule").active:
                domain.extend([("company_id", "=", company_id.id)])
            contact = self.search(domain)

            if contact:
                name = (
                    contact.name
                    if len(contact) == 1
                    else ", ".join([x.name for x in contact if x.name])
                )
                raise UserError(
                    _("RNC/Cédula %s is already assigned to %s") % (number, name)
                )

            is_rnc = len(number) == 9
            try:
                rnc.validate(number) if is_rnc else cedula.validate(number)
            except Exception:
                _logger.warning("RNC/Ced is invalid for partner {}".format(self.name))

            partner_json = self.get_contact_data(number)
            if partner_json and partner_json.get("data"):
                data = dict(partner_json["data"][0])
                result["name"] = data["business_name"]
                result["ref"] = data.get("tradename")
                result["vat"] = number
                if not result.get("phone") and data.get("phone"):
                    result["phone"] = data["phone"]
                if not result.get("street"):
                    address = ""
                    if data.get("street") and not data.get("street").isspace():
                        address += data["street"]
                    if (
                        data.get("street_number")
                        and not data.get("street_number").isspace()
                    ):
                        address += ", " + data["street_number"]
                    if data.get("sector") and not data.get("sector").isspace():
                        address += ", " + data["sector"]
                    result["street"] = address

                if model == "res.partner":
                    result["is_company"] = True if is_rnc else False

            else:
                try:
                    dgii_vals = rnc.check_dgii(number)
                except Exception:
                    pass
                if not bool(dgii_vals):
                    result["vat"] = number
                else:
                    result["name"] = dgii_vals.get("name", False)
                    result["vat"] = dgii_vals.get("rnc")
                    if model == "res.partner":
                        result["is_company"] = is_rnc
            return result

    def _get_updated_vals(self, vals):
        new_vals = {}
        if any([val in vals for val in ["name", "vat"]]):
            vat = vals["vat"] if vals.get("vat") else vals.get("name")
            result = self.with_context(model=self._name).validate_rnc_cedula(vat)
            if result is not None:
                if "name" in result:
                    new_vals["name"] = result.get("name")
                new_vals["vat"] = result.get("vat")
                # Without an answer of the service the typed values are kept
                if result.get("ref"):
                    new_vals["ref"] = result["ref"]
                if "is_company" in result:
                    new_vals["is_company"] = result["is_company"]
                if result.get("phone") and not vals.get("phone"):
                    new_vals["phone"] = result["phone"]
                if result.get("street") and not vals.get("street"):
                    new_vals["street"] = result["street"]
        return new_vals

    @api.model_create_multi
    def create(self, vals_list):
        validated_vals = []
        for vals in vals_list:
            new_vals = self._get_updated_vals(vals)
            vals.update(new_vals)
            validated_vals.append(new_vals)
        partners = super(ResPartner, self).create(vals_list)
        # Odoo recomputes is_company from the VAT on create, keep the validated value
        for partner, new_vals in zip(partners, validated_vals):
            if "is_company" in new_vals:
                partner.is_company = new_vals["is_company"]
        return partners

    @api.model
    def name_create(self, name):
        if self.env.context.get("install_mode", False):
            return super(ResPartner, self).name_create(name)
        if self._rec_name:
            if name.isdigit():
                partner = self.search([("vat", "=", name)])
                if partner:
                    return partner[:1].id, partner[:1].display_name
                else:
                    new_partner = self.create({"vat": name})
                    return new_partner.id, new_partner.display_name
            else:
                return super(ResPartner, self).name_create(name)
