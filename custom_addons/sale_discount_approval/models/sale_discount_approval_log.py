from odoo import api, fields, models
from odoo.exceptions import AccessError


class SaleDiscountApprovalLog(models.Model):
    _name = "sale.discount.approval.log"
    _description = "Sales Discount Approval Log"

    _order = "date desc, id desc"

    order_id = fields.Many2one(
        "sale.order",
        string="Sales Order",
        required=True,
        ondelete="cascade",
        index=True,
    )
    user_id = fields.Many2one(
        "res.users",
        string="User",
        default=lambda self: self.env.user,
    )
    action = fields.Selection(
        [
            ("request", "Request"),
            ("approve", "Approve"),
            ("reject", "Reject"),
        ],
        string="Action",
        required=True,
    )
    max_discount = fields.Float(string="Maximum Discount (%)")
    date = fields.Datetime(string="Date", default=fields.Datetime.now)
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        related="order_id.company_id",
        store=True,
        index=True,
    )


    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(
                self.env._("Approval log entries are created by the approval workflow only.")
            )
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(self.env._("Approval log entries cannot be modified."))
        return super().write(vals)

    def unlink(self):
        if not self.env.su:
            raise AccessError(self.env._("Approval log entries cannot be deleted."))
        return super().unlink()
