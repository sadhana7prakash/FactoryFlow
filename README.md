
# FactoryFlow — Starter Prototype

A Flask + SQLite starter for the NIT Trichy CDI Winter Internship order-to-audit problem.

## Run on Windows

1. Install Python 3.11 or later.
2. Open this folder in VS Code.
3. Open Terminal > New Terminal.
4. Create a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

5. Install dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

6. Start the application:

   ```powershell
   python app.py
   ```

7. Open http://127.0.0.1:5000 in your browser.

The SQLite database is created automatically as `factoryflow.db`.

## Current starter scope

- Seeded Murukku 200g benchmark product, customers, raw materials and BOM
- Raw-material opening balances and stock movement ledger
- Purchase entry
- Basic BOM-based production run
- Customer order entry, approval stock check and dispatch
- Finished-goods stock derived from stock movements

## Important limitations to complete before submission

This is a learning starter, not a finished or production-ready ERP. It does not yet include login/role permissions, user-entered actual material consumption, damaged packaging capture, invoice PDF, GST reports, payment recording, costing, CSV exports, audit trail, CSRF protection or deployment. Complete and test these before presenting the project as finished.

Never use real customer GSTINs or personal data in the demo. The seeded GSTINs are placeholders.