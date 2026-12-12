
from psycopg2 import errors as pg_errors

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase, new_test_user
from odoo.tools import mute_logger


@tagged("post_install", "-at_install")
class TestDiscountApproval(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.company
        cls.company_a.max_discount_no_approval = 10.0
        cls.company_b = cls.env["res.company"].create({
            "name": "Discount Test Company B",
            "max_discount_no_approval": 30.0,
        })

        group_discount = "sale.group_discount_per_so_line"
        salesman_groups = "sales_team.group_sale_salesman," + group_discount
        approver_groups = (
            "sales_team.group_sale_salesman_all_leads,"
            "sale_discount_approval.group_discount_approver," + group_discount
        )
        cls.salesman = new_test_user(
            cls.env, login="dap_salesman", groups=salesman_groups, company_id=cls.company_a.id,
        )
        cls.salesman_2 = new_test_user(
            cls.env, login="dap_salesman2", groups=salesman_groups, company_id=cls.company_a.id,
        )
        cls.approver = new_test_user(
            cls.env, login="dap_approver", groups=approver_groups, company_id=cls.company_a.id,
            company_ids=[Command.set((cls.company_a | cls.company_b).ids)],
        )
        # approver with the bare approver group: only "own documents" on orders
        cls.approver_own_docs = new_test_user(
            cls.env, login="dap_approver_own",
            groups="sale_discount_approval.group_discount_approver," + group_discount,
            company_id=cls.company_a.id,
        )
        cls.salesman_b = new_test_user(
            cls.env, login="dap_salesman_b", groups=salesman_groups, company_id=cls.company_b.id,
        )
        cls.approver_b = new_test_user(
            cls.env, login="dap_approver_b", groups=approver_groups, company_id=cls.company_b.id,
        )

        cls.partner = cls.env["res.partner"].create({"name": "Discount Test Customer"})
        cls.product = cls.env["product.product"].create({"name": "Discount Test Product", "list_price": 100.0})

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _order(self, discounts=(0.0,), user=None, company=None):
        user = user or self.salesman
        company = company or self.company_a
        return self.env["sale.order"].with_user(user).with_company(company).create({
            "partner_id": self.partner.id,
            "company_id": company.id,
            "user_id": user.id,
            "order_line": [
                Command.create({
                    "product_id": self.product.id,
                    "product_uom_qty": 1.0,
                    "price_unit": 100.0,
                    "discount": discount,
                })
                for discount in discounts
            ],
        })

    def _request(self, order, user=None):
        order.with_user(user or self.salesman).action_request_discount_approval()

    def _approve(self, order):
        order.with_user(self.approver).action_approve_discount()

    def _logs(self, order):
        return order.sudo().discount_approval_log_ids.sorted("id")

    def _approved_order(self, discount=20.0):
        order = self._order([discount])
        self._request(order)
        self._approve(order)
        self.assertEqual(order.discount_approval_state, "approved")
        return order

    # ------------------------------------------------------------------
    # detection
    # ------------------------------------------------------------------
    def test_under_limit_not_required_and_confirms(self):
        order = self._order([5.0])
        self.assertEqual(order.max_line_discount, 5.0)
        self.assertFalse(order.requires_discount_approval)
        self.assertEqual(order.discount_approval_state, "not_required")
        order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.state, "sale")

    def test_equal_to_limit_not_required(self):
        order = self._order([10.0])
        self.assertFalse(order.requires_discount_approval)
        self.assertEqual(order.discount_approval_state, "not_required")

    def test_over_limit_required_and_confirm_blocked(self):
        order = self._order([10.01])
        self.assertTrue(order.requires_discount_approval)
        self.assertEqual(order.discount_approval_state, "required")
        with self.assertRaisesRegex(UserError, order.name):
            order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.state, "draft")

    def test_max_over_several_lines_and_no_lines(self):
        order = self._order([2.0, 15.0, 8.0])
        self.assertEqual(order.max_line_discount, 15.0)
        empty = self._order([])
        self.assertEqual(empty.max_line_discount, 0.0)
        self.assertEqual(empty.discount_approval_state, "not_required")

    def test_display_type_lines_ignored(self):
        order = self._order([5.0])
        order.write({"order_line": [
            Command.create({"display_type": "line_section", "name": "Section", "discount": 90.0}),
            Command.create({"display_type": "line_note", "name": "Note", "discount": 80.0}),
        ]})
        self.assertEqual(order.max_line_discount, 5.0)
        self.assertEqual(order.discount_approval_state, "not_required")

    def test_limit_zero_and_hundred(self):
        order = self._order([0.5])
        self.company_a.max_discount_no_approval = 0.0
        self.assertEqual(order.discount_approval_state, "required")
        zero_discount = self._order([0.0])
        self.assertEqual(zero_discount.discount_approval_state, "not_required")
        self.company_a.max_discount_no_approval = 100.0
        self.assertEqual(order.discount_approval_state, "not_required")
        full = self._order([100.0])
        self.assertEqual(full.discount_approval_state, "not_required")

    # ------------------------------------------------------------------
    # workflow
    # ------------------------------------------------------------------
    def test_request_approve_confirm(self):
        order = self._order([20.0])
        self._request(order)
        self.assertEqual(order.discount_approval_state, "to_approve")
        with self.assertRaises(UserError):
            order.with_user(self.salesman).action_confirm()
        self._approve(order)
        self.assertEqual(order.discount_approval_state, "approved")
        self.assertEqual(order.discount_approved_by, self.approver)
        self.assertTrue(order.discount_approved_date)
        self.assertEqual(order.discount_approved_value, 20.0)
        order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.state, "sale")

    def test_salesman_cannot_approve_or_reject(self):
        order = self._order([20.0])
        self._request(order)
        logs_before = len(self._logs(order))
        with self.assertRaises(AccessError):
            order.with_user(self.salesman).action_approve_discount()
        with self.assertRaises(AccessError):
            order.with_user(self.salesman).action_reject_discount()
        self.assertEqual(order.discount_approval_state, "to_approve")
        self.assertFalse(order.discount_approved_by)
        self.assertEqual(len(self._logs(order)), logs_before)

    def test_approver_needs_access_to_the_order(self):
        order = self._order([20.0])
        self._request(order)
        with self.assertRaises(AccessError):
            order.with_user(self.approver_own_docs).action_approve_discount()
        self.assertEqual(order.discount_approval_state, "to_approve")

    def test_other_salesman_cannot_request(self):
        order = self._order([20.0])
        with self.assertRaises(AccessError):
            order.with_user(self.salesman_2).action_request_discount_approval()

    def test_reject_then_rerequest(self):
        order = self._order([20.0])
        self._request(order)
        order.with_user(self.approver).action_reject_discount()
        self.assertEqual(order.discount_approval_state, "rejected")
        self.assertFalse(order.discount_approved_by)
        with self.assertRaises(UserError):
            order.with_user(self.salesman).action_confirm()
        self._request(order)
        self.assertEqual(order.discount_approval_state, "to_approve")
        self._approve(order)
        self.assertEqual(order.discount_approval_state, "approved")
        self.assertEqual(
            self._logs(order).mapped("action"), ["request", "reject", "request", "approve"],
        )

    def test_invalid_state_transitions(self):
        order = self._order([20.0])
        with self.assertRaises(UserError):
            order.with_user(self.approver).action_approve_discount()
        with self.assertRaises(UserError):
            order.with_user(self.approver).action_reject_discount()
        self._request(order)
        with self.assertRaises(UserError):
            self._request(order)
        self._approve(order)
        with self.assertRaises(UserError):
            self._request(order)
        with self.assertRaises(UserError):
            order.with_user(self.approver).action_approve_discount()
        no_need = self._order([1.0])
        with self.assertRaises(UserError):
            self._request(no_need)

    def test_log_records_and_chatter(self):
        order = self._order([20.0])
        base_messages = len(order.message_ids)

        self._request(order)
        self.assertEqual(len(order.message_ids), base_messages + 1)
        self._approve(order)
        self.assertEqual(len(order.message_ids), base_messages + 2)

        order2 = self._order([20.0])
        base2 = len(order2.message_ids)
        self._request(order2)
        order2.with_user(self.approver).action_reject_discount()
        self.assertEqual(len(order2.message_ids), base2 + 2)

        logs = self._logs(order)
        self.assertEqual(logs.mapped("action"), ["request", "approve"])
        self.assertEqual(logs.mapped("max_discount"), [20.0, 20.0])
        self.assertEqual(logs.mapped("user_id"), self.salesman | self.approver)
        self.assertEqual(logs[0].user_id, self.salesman)
        self.assertEqual(logs[1].user_id, self.approver)
        self.assertEqual(logs.company_id, self.company_a)
        self.assertEqual(self._logs(order2).mapped("action"), ["request", "reject"])
        approve_message = order.message_ids[0]
        self.assertEqual(approve_message.author_id, self.approver.partner_id)
        self.assertIn("approved", approve_message.body)

    # ------------------------------------------------------------------
    # re-approval
    # ------------------------------------------------------------------
    def test_increase_after_approval_requires_again(self):
        order = self._approved_order(20.0)
        order.order_line.sudo().discount = 25.0
        self.assertEqual(order.discount_approval_state, "required")
        self.assertFalse(order.discount_approved_by)
        self.assertFalse(order.discount_approved_date)
        self.assertEqual(order.discount_approved_value, 0.0)
        with self.assertRaises(UserError):
            order.with_user(self.salesman).action_confirm()

    def test_decrease_after_approval_keeps_approval(self):
        order = self._approved_order(20.0)
        order.order_line.sudo().discount = 15.0
        self.assertEqual(order.discount_approval_state, "approved")
        self.assertEqual(order.discount_approved_value, 20.0)
        self.assertEqual(order.discount_approved_by, self.approver)
        order.order_line.sudo().discount = 20.0
        self.assertEqual(order.discount_approval_state, "approved")
        order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.state, "sale")

    def test_lower_below_limit_then_raise_needs_new_approval(self):
        order = self._approved_order(20.0)
        order.order_line.sudo().discount = 5.0
        self.assertEqual(order.discount_approval_state, "not_required")
        order.order_line.sudo().discount = 18.0
        self.assertEqual(order.discount_approval_state, "required")
        self.assertFalse(order.discount_approved_by)

    def test_raise_while_waiting_keeps_to_approve_and_approves_new_value(self):
        order = self._order([20.0])
        self._request(order)
        order.order_line.sudo().discount = 30.0
        self.assertEqual(order.discount_approval_state, "to_approve")
        self._approve(order)
        self.assertEqual(order.discount_approved_value, 30.0)

    def test_company_limit_change_recomputes(self):
        order = self._order([20.0])
        self.assertEqual(order.discount_approval_state, "required")
        self.company_a.max_discount_no_approval = 25.0
        self.assertEqual(order.discount_approval_state, "not_required")
        self.company_a.max_discount_no_approval = 15.0
        self.assertEqual(order.discount_approval_state, "required")

    def test_cancel_and_set_to_quotation(self):
        order = self._approved_order(20.0)
        order.with_user(self.salesman).action_confirm()
        order._action_cancel()
        self.assertEqual(order.state, "cancel")
        order.action_draft()
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.discount_approval_state, "approved")
        order.order_line.sudo().discount = 40.0
        self.assertEqual(order.discount_approval_state, "required")
        with self.assertRaises(UserError):
            order.with_user(self.salesman).action_confirm()

        pending = self._order([20.0])
        self._request(pending)
        pending._action_cancel()
        pending.action_draft()
        self.assertEqual(pending.discount_approval_state, "to_approve")

    def test_copy_is_not_approved(self):
        order = self._approved_order(20.0)
        copy = order.copy()
        self.assertEqual(copy.discount_approval_state, "required")
        self.assertFalse(copy.discount_approved_by)
        self.assertFalse(copy.discount_approved_date)
        self.assertEqual(copy.discount_approved_value, 0.0)
        self.assertFalse(copy.sudo().discount_approval_log_ids)
        with self.assertRaises(UserError):
            copy.with_user(self.salesman).action_confirm()

    # ------------------------------------------------------------------
    # batch confirmation
    # ------------------------------------------------------------------
    def test_batch_confirm_one_error_nothing_confirmed(self):
        blocked_1 = self._order([20.0])
        blocked_2 = self._order([15.0])
        fine = self._order([5.0])
        batch = (blocked_1 | blocked_2 | fine).with_user(self.salesman)
        with self.assertRaises(UserError) as cm:
            batch.action_confirm()
        message = str(cm.exception)
        self.assertIn(blocked_1.name, message)
        self.assertIn(blocked_2.name, message)
        self.assertNotIn(fine.name, message)
        self.assertEqual(set((blocked_1 | blocked_2 | fine).mapped("state")), {"draft"})
        fine.with_user(self.salesman).action_confirm()
        self.assertEqual(fine.state, "sale")

    def test_batch_approve_is_all_or_nothing(self):
        pending = self._order([20.0])
        self._request(pending)
        not_pending = self._order([20.0])
        with self.assertRaises(UserError):
            (pending | not_pending).with_user(self.approver).action_approve_discount()
        self.assertEqual(pending.discount_approval_state, "to_approve")
        self.assertEqual(len(self._logs(pending)), 1)

    # ------------------------------------------------------------------
    # multi company
    # ------------------------------------------------------------------
    def test_two_companies_with_different_limits(self):
        order_a = self._order([20.0], user=self.salesman, company=self.company_a)
        order_b = self._order([20.0], user=self.salesman_b, company=self.company_b)
        self.assertEqual(order_a.discount_approval_state, "required")
        self.assertEqual(order_b.discount_approval_state, "not_required")
        self.assertEqual(
            order_a.with_company(self.company_b).discount_approval_state, "required",
        )
        high_b = self._order([35.0], user=self.salesman_b, company=self.company_b)
        self.assertEqual(high_b.discount_approval_state, "required")
        self.company_b.max_discount_no_approval = 50.0
        self.assertEqual(high_b.discount_approval_state, "not_required")
        self.assertEqual(order_a.discount_approval_state, "required")

    def test_settings_value_is_saved_per_company(self):
        settings = self.env["res.config.settings"].with_company(self.company_b).create({
            "max_discount_no_approval": 25.0,
        })
        settings.execute()
        self.assertEqual(self.company_b.max_discount_no_approval, 25.0)
        self.assertEqual(self.company_a.max_discount_no_approval, 10.0)

    def test_log_multi_company_rule(self):
        order_a = self._approved_order(20.0)
        order_b = self._order([40.0], user=self.salesman_b, company=self.company_b)
        order_b.with_user(self.salesman_b).action_request_discount_approval()

        log_model = self.env["sale.discount.approval.log"]
        logs_a = self._logs(order_a)
        logs_b = self._logs(order_b)
        test_log_ids = (logs_a | logs_b).ids

        visible_b = log_model.with_user(self.approver_b).search([
            ("id", "in", test_log_ids),
        ])
        self.assertEqual(set(visible_b.mapped("order_id").ids), {order_b.id})

        visible_a = log_model.with_user(self.approver).with_company(self.company_a).search([
            ("id", "in", test_log_ids),
        ])
        self.assertEqual(set(visible_a.mapped("order_id").ids), {order_a.id})

        both = log_model.with_user(self.approver).with_context(
            allowed_company_ids=(self.company_a | self.company_b).ids,
        ).search([
            ("id", "in", test_log_ids),
        ])
        self.assertEqual(
            set(both.mapped("order_id").ids),
            {order_a.id, order_b.id},
        )

        with self.assertRaises(AccessError):
            logs_a.with_user(self.approver_b).read(["action"])

        with self.assertRaises(AccessError):
            order_a.with_user(self.approver_b).action_approve_discount()

    def test_log_visibility_follows_order_visibility(self):
        order = self._approved_order(20.0)
        logs = self._logs(order)
        log_model = self.env["sale.discount.approval.log"]

        salesman_logs = log_model.with_user(self.salesman).search([
            ("id", "in", logs.ids),
        ])
        self.assertEqual(
            set(salesman_logs.mapped("order_id").ids),
            {order.id},
        )

        other_salesman_logs = log_model.with_user(self.salesman_2).search([
            ("id", "in", logs.ids),
        ])
        self.assertFalse(other_salesman_logs)

        approver_logs = log_model.with_user(self.approver).search([
            ("id", "in", logs.ids),
        ])
        self.assertEqual(
            set(approver_logs.mapped("order_id").ids),
            {order.id},
        )

    # ------------------------------------------------------------------
    # constraints
    # ------------------------------------------------------------------
    def test_company_limit_constraint(self):
        for bad_value in (150.0, -1.0):
            with self.assertRaises(pg_errors.CheckViolation), mute_logger("odoo.sql_db"):
                self.company_a.write({"max_discount_no_approval": bad_value})
                self.company_a.flush_recordset()

    def test_invalid_line_discount(self):
        order = self._order([5.0])
        for bad_value in (100.01, 101.0, -0.5):
            with self.assertRaises(ValidationError):
                order.order_line.write({"discount": bad_value})
        with self.assertRaises(ValidationError):
            self._order([150.0])
        order.order_line.write({"discount": 100.0})
        order.order_line.write({"discount": 0.0})

    # ------------------------------------------------------------------
    # server-side security (RPC / ORM bypass attempts)
    # ------------------------------------------------------------------
    def test_salesman_cannot_write_approval_fields(self):
        order = self._order([20.0])
        for vals in (
            {"discount_approval_state": "approved"},
            {"discount_approval_state": "not_required"},
            {"requires_discount_approval": False},
            {"max_line_discount": 0.0},
            {"discount_approved_by": self.approver.id},
            {"discount_approved_date": "2026-01-01 00:00:00"},
            {"discount_approved_value": 99.0},
        ):
            with self.assertRaises(AccessError, msg=str(vals)):
                order.with_user(self.salesman).write(vals)
        self.assertEqual(order.discount_approval_state, "required")
        with self.assertRaises(UserError):
            order.with_user(self.salesman).action_confirm()

    def test_approver_cannot_write_approval_fields_directly_either(self):
        order = self._order([20.0])
        with self.assertRaises(AccessError):
            order.with_user(self.approver).write({"discount_approval_state": "approved"})

    def test_salesman_cannot_create_order_with_approval_fields(self):
        with self.assertRaises(AccessError):
            self.env["sale.order"].with_user(self.salesman).create({
                "partner_id": self.partner.id,
                "discount_approval_state": "approved",
            })

    def test_salesman_cannot_skip_confirmation_by_writing_state(self):
        order = self._order([20.0])
        with self.assertRaises(UserError):
            order.with_user(self.salesman).write({"state": "sale"})
        self.assertEqual(order.state, "draft")
        with self.assertRaises(UserError):
            self.env["sale.order"].with_user(self.salesman).create({
                "partner_id": self.partner.id,
                "state": "sale",
                "order_line": [Command.create({
                    "product_id": self.product.id, "price_unit": 100.0, "discount": 50.0,
                })],
            })

    def test_audit_log_cannot_be_forged_or_changed(self):
        order = self._order([20.0])
        log_model = self.env["sale.discount.approval.log"]
        forged = {
            "order_id": order.id,
            "user_id": self.approver.id,
            "action": "approve",
            "max_discount": 20.0,
        }
        for user in (self.salesman, self.approver):
            with self.assertRaises(AccessError):
                log_model.with_user(user).create(forged)
        with self.assertRaises(AccessError):
            order.with_user(self.salesman).write({
                "discount_approval_log_ids": [Command.create(forged)],
            })
        self._request(order)
        log = self._logs(order)
        for user in (self.salesman, self.approver):
            with self.assertRaises(AccessError):
                log.with_user(user).write({"action": "approve"})
            with self.assertRaises(AccessError):
                log.with_user(user).unlink()
        self.assertEqual(log.action, "request")

    def test_salesman_form_edit_still_works_and_recomputes(self):
        order = self._approved_order(20.0)
        with Form(order.with_user(self.salesman)) as form:
            with form.order_line.edit(0) as line:
                line.discount = 35.0
        self.assertEqual(order.discount_approval_state, "required")
        self.assertEqual(order.max_line_discount, 35.0)
        self.assertFalse(order.discount_approved_by)
        with Form(order.with_user(self.salesman)) as form:
            with form.order_line.edit(0) as line:
                line.discount = 5.0
        self.assertEqual(order.discount_approval_state, "not_required")

    # ------------------------------------------------------------------
    # views, menu, report
    # ------------------------------------------------------------------
    def test_form_buttons_depend_on_group(self):
        view_id = self.env.ref("sale.view_order_form").id
        arch_approver = self.env["sale.order"].with_user(self.approver).get_view(view_id, "form")["arch"]
        arch_salesman = self.env["sale.order"].with_user(self.salesman).get_view(view_id, "form")["arch"]
        for arch in (arch_approver, arch_salesman):
            self.assertIn("action_request_discount_approval", arch)
            self.assertIn("discount_approval_warning", arch)
            self.assertIn("discount_approval_log_ids", arch)
        self.assertIn("action_approve_discount", arch_approver)
        self.assertIn("action_reject_discount", arch_approver)
        self.assertNotIn("action_approve_discount", arch_salesman)
        self.assertNotIn("action_reject_discount", arch_salesman)

    def test_search_filter_awaiting_approval(self):
        view_id = self.env.ref("sale.view_sales_order_filter").id
        arch = self.env["sale.order"].get_view(view_id, "search")["arch"]
        self.assertIn("awaiting_discount_approval", arch)
        waiting = self._order([20.0])
        self._request(waiting)
        other = self._order([20.0])
        found = self.env["sale.order"].search([
            ("discount_approval_state", "=", "to_approve"),
        ])
        self.assertIn(waiting, found)
        self.assertNotIn(other, found)

    def test_menu_visible_to_approvers_only(self):
        menu = self.env.ref("sale_discount_approval.sale_discount_approval_log_menu")
        self.assertEqual(menu.parent_id, self.env.ref("sale.sale_order_menu"))
        menu_model = self.env["ir.ui.menu"]
        self.assertIn(menu.id, menu_model.with_user(self.approver)._visible_menu_ids())
        self.assertNotIn(menu.id, menu_model.with_user(self.salesman)._visible_menu_ids())

    def test_report_shows_approval_line_only_when_approved(self):
        report = self.env["ir.actions.report"]
        order = self._order([20.0])
        html = report._render_qweb_html("sale.action_report_saleorder", order.ids)[0].decode()
        self.assertNotIn("Discount approved by", html)
        self._request(order)
        html = report._render_qweb_html("sale.action_report_saleorder", order.ids)[0].decode()
        self.assertNotIn("Discount approved by", html)
        self._approve(order)
        html = report._render_qweb_html("sale.action_report_saleorder", order.ids)[0].decode()
        self.assertIn("Discount approved by", html)
        self.assertIn(self.approver.name, html)
        order.order_line.sudo().discount = 30.0
        html = report._render_qweb_html("sale.action_report_saleorder", order.ids)[0].decode()
        self.assertNotIn("Discount approved by", html)

    def test_status_field_is_tracked(self):
        self.assertIn("discount_approval_state", self.env["sale.order"]._track_get_fields())
        order = self._approved_order(20.0)
        self.env.cr.precommit.run()
        with Form(order.with_user(self.salesman)) as form:
            with form.order_line.edit(0) as line:
                line.discount = 35.0
        self.env.cr.precommit.run()
        tracked = order.sudo().message_ids.tracking_value_ids.filtered(
            lambda value: value.field_id.name == "discount_approval_state"
        )
        self.assertTrue(
            tracked,
            "the automatic fall-back to 'Approval Required' must be tracked",
        )

    def test_settings_view_contains_limit_field(self):
        arch = self.env["res.config.settings"].get_view(
            self.env.ref("sale.res_config_settings_view_form").id, "form",
        )["arch"]
        self.assertIn('name="max_discount_no_approval"', arch)
