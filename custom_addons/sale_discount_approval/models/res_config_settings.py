from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    max_discount_no_approval = fields.Float(
        related="company_id.max_discount_no_approval",
        readonly=False,
    )
