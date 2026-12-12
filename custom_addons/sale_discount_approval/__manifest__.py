{
    "name": "Sales Discount Approval",
    "version": "19.0.1.0.0",
    "summary": "Block quotation confirmation until high line discounts are approved",
    "description": """
Sales Discount Approval
=======================
* Per-company limit for line discounts that do not need approval.
* Request / approve / reject workflow with an audit log and chatter messages.
* Confirmation is blocked server-side until a Discount Approver signs off.
* Approval line on the printed quotation.
    """,
    "category": "Sales/Sales",
    "author": "HST Technical Team (training task)",
    "license": "LGPL-3",
    "depends": [
        "sale_management",
        "mail",
    ],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "views/res_config_settings_views.xml",
        "views/sale_order_views.xml",
        "views/sale_discount_approval_log_views.xml",
        "report/sale_order_report.xml",
    ],
    "installable": True,
    "application": False,
}
