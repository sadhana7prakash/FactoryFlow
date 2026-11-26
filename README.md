
# FactoryFlow
### Manufacturing, Inventory & Order Management System

FactoryFlow is a web-based manufacturing management application developed using **Python Flask and SQLite**. It provides an integrated platform for managing production, inventory, customer orders, GST invoicing, production costing and business reports.

The system aims to simplify manufacturing operations, improve stock accuracy and provide better visibility into production and financial activities.

## Key Features

- **User Management:** Secure authentication and role-based access for administrators, salespersons, production supervisors, accountants and owners.
- **Inventory Management:** Raw material tracking, purchase entries, stock movements and finished goods management.
- **Production Management:** BOM-based production, material consumption, output, wastage and variance tracking.
- **Order Management:** Customer orders, approval workflows, stock verification and dispatch.
- **GST Invoicing:** Tax calculations, invoice generation and PDF downloads.
- **Production Costing:** Material, packaging, labour and overhead cost calculations.
- **Reports & Audit:** Sales, purchase, production, GST, inventory and payment reports with date filters and CSV exports.

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, Flask |
| Database | SQLite |
| Frontend | HTML, CSS, Bootstrap |
| Templating | Jinja2 |
| PDF Generation | ReportLab |
| Data Export | CSV |

## Installation & Setup

**1. Clone the repository**
```bash
git clone <https://github.com/sadhana7prakash/FactoryFlow.git>
cd FactoryFlow
```

**2. Create and activate a virtual environment**
```bash
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**3. Install dependencies**
```bash
pip install -r requirements.txt
```

**4. Run the application**
```bash
python app.py
```

Open your browser and visit:

`http://127.0.0.1:5000`

The SQLite database is initialized automatically when the application starts.

## Benchmark Scenario

The application uses the mandatory Murukku 200g manufacturing scenario from the NIT Trichy CDI Winter Internship problem statement to validate production, inventory, wastage, costing, GST invoicing and order processing.

Murukku is the benchmark product; the application is designed to support additional products and pack sizes.

## Project Structure

```text
FactoryFlow/
├── app.py
├── requirements.txt
├── README.md
├── templates/
├── static/
└── factoryflow.db
```

## Future Enhancements

- Offline mobile order entry and synchronization.
- Barcode-based inventory tracking.
- Batch and expiry-date management.
- Advanced analytics and dashboards.
- Cloud deployment and accounting software integration.

## Project Information

- **Project:** FactoryFlow
- **Domain:** Manufacturing & Business Management
- **Developed for:** NIT Trichy – Centre for Digital Infrastructure (CDI), Winter Internship 2026
- **Framework:** Flask
- **Database:** SQLite

---

*This project uses demonstration data. Real customer information and GSTINs should not be used in the demo environment.*
