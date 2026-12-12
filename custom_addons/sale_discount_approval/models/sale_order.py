from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare

APPROVER_GROUP = "sale_discount_approval.group_discount_approver"


class SaleOrder(models.Model):
    _inherit = "sale.order"


    _DISCOUNT_APPROVAL_PROTECTED_FIELDS = frozenset({
        "max_line_discount",
        "requires_discount_approval",
        "discount_approval_state",
        "discount_approved_by",
        "discount_approved_date",
        "discount_approved_value",
    })

    # ------------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------------
    max_line_discount = fields.Float(
        string="Highest Line Discount (%)",
        compute="_compute_max_line_discount",
        store=True,
    )
    requires_discount_approval = fields.Boolean(
        string="Requires Discount Approval",
        compute="_compute_requires_discount_approval",
        store=True,
    )
    discount_approval_state = fields.Selection(
        [
            ("not_required", "Not Required"),
            ("required", "Approval Required"),
            ("to_approve", "To Approve"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        string="Approval Status",
        compute="_compute_discount_approval_state",
        store=True,
        readonly=False,
        tracking=True,
        copy=False,
    )
    # These three are filled by the workflow methods.  They share the compute
    # method of the status only so that stale approval data is cleared as soon

    discount_approved_by = fields.Many2one(
        "res.users",
        string="Approved By",
        compute="_compute_discount_approval_state",
        store=True,
        readonly=True,
        copy=False,
    )
    discount_approved_date = fields.Datetime(
        string="Approved On",
        compute="_compute_discount_approval_state",
        store=True,
        readonly=True,
        copy=False,
    )
    discount_approved_value = fields.Float(
        string="Approved Discount (%)",
        compute="_compute_discount_approval_state",
        store=True,
        readonly=True,
        copy=False,
    )
    discount_approval_log_ids = fields.One2many(
        "sale.discount.approval.log",
        "order_id",
        string="Discount Approval Log",
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("order_line.discount", "order_line.display_type")
    def _compute_max_line_discount(self):
        for order in self:
            order.max_line_discount = max(
                order.order_line.filtered(lambda line: not line.display_type).mapped("discount"),
                default=0.0,
            )

    @api.depends("max_line_discount", "company_id.max_discount_no_approval")
    def _compute_requires_discount_approval(self):
        precision = self.env["decimal.precision"].precision_get("Discount")
        for order in self:
            # The company of the *order*, never self.env.company.
            order.requires_discount_approval = float_compare(
                order.max_line_discount,
                order.company_id.max_discount_no_approval,
                precision_digits=precision,
            ) > 0

    @api.depends("requires_discount_approval", "max_line_discount")
    def _compute_discount_approval_state(self):
        precision = self.env["decimal.precision"].precision_get("Discount")
        for order in self:
            current = order.discount_approval_state
            if not order.requires_discount_approval:
                state = "not_required"
            elif current == "approved" and float_compare(
                order.max_line_discount, order.discount_approved_value, precision_digits=precision
            ) <= 0:
                state = "approved"
            elif current == "to_approve":
                state = "to_approve"
            else:
                state = "required"
            order.discount_approval_state = state
            if state == "required":

                order.discount_approved_by = False
                order.discount_approved_date = False
                order.discount_approved_value = 0.0
            else:
                order.discount_approved_by = order.discount_approved_by
                order.discount_approved_date = order.discount_approved_date
                order.discount_approved_value = order.discount_approved_value

    # ------------------------------------------------------------------
    # Server-side protection against direct ORM / RPC manipulation
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                self._check_discount_approval_fields_not_forged(vals)
        orders = super().create(vals_list)
        if not self.env.su:
            # nobody may create an already confirmed order that skips the approval
            orders.filtered(lambda order: order.state == "sale")._check_discount_approval_before_confirmation()
        return orders

    def write(self, vals):
        if not self.env.su:
            self._check_discount_approval_fields_not_forged(vals)
            if vals.get("state") == "sale":
                self._check_discount_approval_before_confirmation()
        return super().write(vals)

    @api.model
    def _check_discount_approval_fields_not_forged(self, vals):
        forged = self._DISCOUNT_APPROVAL_PROTECTED_FIELDS.intersection(vals)
        if forged:
            raise AccessError(self.env._(
                "The discount approval fields can only be changed through the approval workflow (%(fields)s).",
                fields=", ".join(sorted(forged)),
            ))

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    def _check_discount_approver_rights(self, message):
        # Checked on the server: hiding the buttons in the view is not enough.
        if not self.env.user.has_group(APPROVER_GROUP):
            raise AccessError(message)

    def _apply_discount_approval_decision(self, action, values, message):
        """Write the new approval data, the audit log entry and the chatter
        message of one order.

        The write and the log creation run in superuser mode because the
        protected fields and the log are closed to everybody else (see
        create()/write()); ``self.env.user`` is still the real user.  Tracking
        is disabled for this write because the message posted below already
        describes the change (exactly one chatter message per action).
        """
        self.ensure_one()
        user = self.env.user
        order = self.sudo().with_context(mail_notrack=True)
        order.write(values)
        order.env["sale.discount.approval.log"].create({
            "order_id": order.id,
            "user_id": user.id,
            "action": action,
            "max_discount": order.max_line_discount,
        })
        order.message_post(body=message, message_type="comment", subtype_xmlid="mail.mt_note")

    def action_request_discount_approval(self):
        self.check_access("write")
        for order in self:
            if order.discount_approval_state not in ("required", "rejected"):
                labels = dict(order._fields["discount_approval_state"]._description_selection(self.env))
                raise UserError(self.env._(
                    "Order %(order)s cannot be submitted for discount approval (current status: %(state)s).",
                    order=order.name,
                    state=labels[order.discount_approval_state],
                ))
        for order in self:
            order._apply_discount_approval_decision(
                "request",
                {
                    "discount_approval_state": "to_approve",
                    "discount_approved_by": False,
                    "discount_approved_date": False,
                    "discount_approved_value": 0.0,
                },
                self.env._(
                    "Discount approval requested by %(user)s (highest line discount: %(discount).2f%%).",
                    user=self.env.user.name,
                    discount=order.max_line_discount,
                ),
            )
        return True

    def action_approve_discount(self):
        self._check_discount_approver_rights(
            self.env._("Only Discount Approvers can approve discounts.")
        )
        self.check_access("write")
        for order in self:
            if order.discount_approval_state != "to_approve":
                raise UserError(self.env._(
                    "Order %(order)s has no pending discount approval request.", order=order.name
                ))
        for order in self:
            order._apply_discount_approval_decision(
                "approve",
                {
                    "discount_approval_state": "approved",
                    "discount_approved_by": self.env.user.id,
                    "discount_approved_date": fields.Datetime.now(),
                    "discount_approved_value": order.max_line_discount,
                },
                self.env._(
                    "Discount approved by %(user)s (approved up to %(discount).2f%%).",
                    user=self.env.user.name,
                    discount=order.max_line_discount,
                ),
            )
        return True

    def action_reject_discount(self):
        self._check_discount_approver_rights(
            self.env._("Only Discount Approvers can reject discounts.")
        )
        self.check_access("write")
        for order in self:
            if order.discount_approval_state != "to_approve":
                raise UserError(self.env._(
                    "Order %(order)s has no pending discount approval request.", order=order.name
                ))
        for order in self:
            order._apply_discount_approval_decision(
                "reject",
                {
                    "discount_approval_state": "rejected",
                    "discount_approved_by": False,
                    "discount_approved_date": False,
                    "discount_approved_value": 0.0,
                },
                self.env._(
                    "Discount rejected by %(user)s (highest line discount: %(discount).2f%%).",
                    user=self.env.user.name,
                    discount=order.max_line_discount,
                ),
            )
        return True

    # ------------------------------------------------------------------
    # Confirmation
    # ------------------------------------------------------------------
    def _check_discount_approval_before_confirmation(self):
        blocked = self.filtered(
            lambda order: order.requires_discount_approval and order.discount_approval_state != "approved"
        )
        if blocked:
            raise UserError(self.env._(
                "These orders have discounts above the allowed limit and need an approved "
                "discount before they can be confirmed: %(orders)s",
                orders=", ".join(blocked.mapped("name")),
            ))

    def action_confirm(self):
        # Checked for the whole batch first: one error, nothing confirmed.
        self._check_discount_approval_before_confirmation()
        return super().action_confirm()
