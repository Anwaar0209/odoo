# Sales Discount Approval

An Odoo 19 module that introduces a discount approval workflow for sales quotations. It prevents quotations with discounts above the configured company limit from being confirmed until an authorized Discount Approver approves them.

## Features

- **Company-specific discount limit:** Configure the maximum line discount that does not require approval. The default is 10%.
- **Automatic approval requirement:** A quotation requires approval when at least one product line has a discount greater than the company's configured limit.
- **Approval workflow:** Salespeople can request approval. Authorized Discount Approvers can approve or reject the request.
- **Confirmation protection:** Quotations requiring approval cannot be confirmed until approval is granted.
- **Approval tracking:** Approval status, approver, approval date, and approved discount are recorded.
- **Audit log:** Requests, approvals, and rejections are recorded in an audit log and communicated through the chatter.
- **Re-approval validation:** Increasing a discount above the previously approved value requires a new approval. Reducing the discount does not revoke an existing approval.
- **Quotation PDF:** Approved quotations display an approval statement identifying the approver and approval date.
- **Multi-company support:** Each company maintains its own discount threshold.

## Technical Information

| Item | Value |
|---|---|
| Odoo Version | 19.0 |
| Module Name | `sale_discount_approval` |
| Version | `19.0.1.0.0` |
| Category | Sales |
| License | LGPL-3 |
| Dependencies | `sale_management`, `mail` |

## Installation

1. Copy the `sale_discount_approval` directory into an Odoo custom addons directory.
2. Make sure the custom addons directory is included in the Odoo `addons_path`.
3. Restart the Odoo server.
4. Update the Apps list.
5. Search for **Sales Discount Approval** and install the module.

To upgrade the module from the command line:

```bash
python odoo-bin -c odoo.conf -d YOUR_DATABASE -u sale_discount_approval --stop-after-init
```

## Configuration

1. Open the Sales application.
2. Navigate to Sales Settings.
3. Locate **Max Discount Without Approval (%)**.
4. Set the required percentage and save.

The setting is company-specific. The default value is 10%.

## How to Use

### 1. Create a Quotation

Create a sales quotation and add products with line discounts.

- If all product-line discounts are less than or equal to the company limit, approval is not required.
- If any product-line discount exceeds the limit, the quotation requires approval and displays a warning.

### 2. Request Approval

The salesperson clicks **Request Discount Approval**.

The system changes the approval status to **To Approve**, records the request in the audit log, and posts a message in the chatter.

### 3. Approve or Reject

A user assigned to the **Discount Approver** group can review the request and choose:

- **Approve:** Records the approver, approval date, and approved discount.
- **Reject:** Records the rejection and updates the approval status.

### 4. Confirm the Quotation

A quotation requiring approval cannot be confirmed until it has an approved discount request.

The confirmation validation is enforced server-side.

### 5. Review Approval History

Approval history is available from the quotation's Discount Approval tab. Authorized approvers can also access the Discount Approvals menu under Sales.

## Security

The module introduces a **Discount Approver** security group.

- Salespeople can request discount approval.
- Discount Approvers can approve or reject requests.
- Approval actions are protected by server-side access checks.
- Approval log access is controlled through access rights and record rules.
- Approval audit records are protected against direct modification and deletion through the ORM.

## Automated Tests

The module includes automated tests covering discount thresholds, approval requests, approval and rejection, confirmation blocking, access rights, audit logs, multi-company behavior, and changes made after approval.

Latest test execution:

```text
40 post-tests
0 failed
0 error(s)
```

Run the test suite using:

```powershell
.\.venv\Scripts\python.exe .\odoo-bin -c .\odoo.conf -d odoo19_dev -u sale_discount_approval --test-enable --stop-after-init --log-level=test
```

## Screenshots

The `screenshots/` directory contains demonstration screenshots for:

- Quotation discount warning.
- Approval request.
- Discount approval log.
- Approved quotation PDF.

## Dependencies

- `sale_management`
- `mail`

## License

LGPL-3
