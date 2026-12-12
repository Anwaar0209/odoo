from odoo import api, models
from odoo.exceptions import ValidationError


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.constrains("discount")
    def _check_discount_range(self):
        for line in self:
            if line.discount < 0 or line.discount > 100:
                raise ValidationError(
                    self.env._("The discount must be between 0%% and 100%% (got %(value)s%%).", value=line.discount)
                )
