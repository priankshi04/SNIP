# SNIP – Smart Navigation and Information Platform

A secure, workspace-based platform for creating, managing, sharing, and accessing links through a centralized system.

SNIP provides organizations with a structured way to manage users, workspaces, and links while maintaining controlled access through authentication, authorization, and link-sharing permissions.

---

## 1. Project Overview

SNIP (Smart Navigation and Information Platform) is a web-based application designed to simplify link management and information sharing within organizations.

The platform allows administrators to manage organizational users, coordinators to create and manage workspaces, and workspace members to access links according to their assigned permissions.

It also supports short links and QR codes, making information easier to access and share.

The application follows a role-based access model and uses tenant-based data isolation to ensure that organizational data remains separated.

## 2. Key Features

### Authentication and Account Management
- User registration and login.
- Email-based OTP verification.
- Password-based authentication.
- Magic-link authentication flows.
- Google OAuth 2.0 and OpenID Connect integration.
- Secure access-token-based authentication.

### User and Role Management
- Administrator-controlled user invitations.
- Support for ADMIN, COORDINATOR, MEMBER, and VIEWER roles.
- Account activation and verification.
- Tenant-level user isolation.

### Workspace Management
- Coordinators can create and manage their own workspaces.
- Workspace members can be assigned MEMBER or VIEWER permissions.
- Workspace membership management.
- Workspace archiving.
- Members can access their assigned workspaces.

### Link Management
- Create and manage short links.
- Update destination URLs.
- Access links according to workspace permissions.
- Support individual link sharing.
- Expiration-based link access control.
- Redirect users from short URLs to their destination URLs.

### QR Code Generation
- Generate QR codes for short links.
- Store generated QR code images using MinIO object storage.
- Access links through QR code scanning.

### Security
- Tenant-level data isolation.
- Role-based access control.
- Workspace ownership validation.
- Link-sharing authorization.
- Expiration validation for shared links.
- Secure password handling.

## 3. Technology Stack

| Component | Technology |
|---|---|
| Frontend | React, TypeScript |
| Build Tool | Vite |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Database Migrations | Alembic |
| Authentication | JWT / OAuth 2.0 / OpenID Connect |
| Email Testing | Mailpit |
| Object Storage | MinIO |
| API Documentation | Swagger UI / OpenAPI |
| Development Tunneling | ngrok |

## 4. System Architecture

SNIP follows a client-server architecture.

```text
          USER
            |
            v
     React Frontend
       (Vite)
            |
            | HTTP Requests
            v
      FastAPI Backend
            |
     +------+------+
     |      |      |
     v      v      v
 PostgreSQL MinIO Mailpit
 Database  Storage Email
```

### Frontend
The frontend provides the user interface for authentication, workspace management, user management, and link operations.

### Backend
The FastAPI backend handles:
- API requests and responses.
- Authentication and authorization.
- Business logic.
- Workspace and membership operations.
- Link creation, sharing, and redirection.
- QR code generation.

### Database
PostgreSQL stores application data, including:
- Tenants.
- Users.
- Workspaces.
- Workspace memberships.
- Links.
- Link-sharing records.
- Authentication-related records.

### Object Storage
MinIO is used to store generated QR code images.

### Email Service
Mailpit is used during development to capture and inspect outgoing emails without sending them to real recipients.

## 5. Role-Based Access Model

SNIP supports four primary roles.

| Role | Responsibilities |
|---|---|
| ADMIN | Manages organizational users and invitations. |
| COORDINATOR | Creates and manages owned workspaces and assigns members. |
| MEMBER | Accesses assigned workspaces and manages permitted links. |
| VIEWER | Has read-only access to authorized workspaces or individually shared links. |

### Permission Overview

- Administrators do not automatically receive workspace access.
- Coordinators manage only the workspaces they own.
- Members access workspaces assigned to them.
- Viewers have read-only access.
- Individual link sharing can grant access independently of workspace membership.
- All access is validated by the backend.

## 6. Multi-Tenant Architecture

SNIP uses a tenant-based architecture.

Each organization is represented by a separate tenant. Users and workspaces are associated with their respective tenant.

Tenant isolation ensures that:
- Users can only access data belonging to their tenant.
- Workspace operations are restricted to the relevant tenant.
- Cross-tenant membership assignments are prevented.
- Unauthorized access to another organization's resources is rejected.

## 7. Project Structure

The project is organized into separate frontend and backend applications.

```text
SNIP/
│
├── backend/
│   ├── app/
│   │   ├── core/
│   │   ├── database/
│   │   ├── models/
│   │   ├── routers/
│   │   ├── schemas/
│   │   ├── services/
│   │   └── main.py
│   │
│   ├── alembic/
│   ├── alembic.ini
│   ├── requirements.txt
│   └── .env
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── services/
│   │   ├── types/
│   │   └── ...
│   │
│   ├── package.json
│   └── .env
│
└── README.md
```

*Note: Directory names may differ slightly depending on the local project layout.*

## 8. Installation and Setup

### Prerequisites

Install the following before running the project:

- Python 3.10 or later.
- Node.js 18 or later.
- npm.
- PostgreSQL.
- MinIO.
- Git.

### 8.1 Clone the Repository

```bash
git clone <YOUR_REPOSITORY_URL>
cd SNIP
```

### 8.2 Backend Setup

Navigate to the backend directory:

```bash
cd backend
```

Create a virtual environment:

```bash
python -m venv venv
```

Activate it on Windows:

```powershell
.\venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the backend environment variables in `.env`.

The configuration should include the required database connection, authentication secrets, email settings, OAuth credentials, and MinIO connection details.

Do not commit real credentials or secret keys to version control.

### 8.3 Database Setup

Create the PostgreSQL database and configure its connection in the backend environment.

Apply database migrations:

```bash
alembic upgrade head
```

### 8.4 Start the Backend

From the backend directory:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8002
```

Backend API:

```text
http://127.0.0.1:8002
```

Swagger API documentation:

```text
http://127.0.0.1:8002/docs
```

OpenAPI schema:

```text
http://127.0.0.1:8002/openapi.json
```

### 8.5 Frontend Setup

Open another terminal and navigate to the frontend directory:

```bash
cd frontend
```

Install dependencies:

```bash
npm install
```

Start the development server:

```bash
npm run dev
```

The frontend development URL is displayed in the terminal after the server starts.

## 9. Environment Configuration

The backend and frontend require environment-specific configuration.

Typical backend configuration categories include:

| Configuration | Purpose |
|---|---|
| Database URL | PostgreSQL connection |
| JWT Secret | Token signing |
| Email SMTP | Outgoing email configuration |
| Google Client ID | Google OAuth integration |
| Google Client Secret | OAuth client authentication |
| OAuth Redirect URI | OAuth callback |
| MinIO Endpoint | Object storage connection |
| MinIO Access Credentials | Object storage authentication |
| Public Application URL | Short-link and QR-code destination |

Frontend configuration should include the appropriate backend API base URL.

Use your project's existing environment variable names and configuration classes when setting these values.

**Never commit `.env` files, passwords, access tokens, OAuth secrets, or database credentials.**

## 10. API Documentation

SNIP exposes REST APIs through FastAPI.

API documentation is automatically generated using OpenAPI.

After starting the backend, visit:

```text
http://127.0.0.1:8002/docs
```

The Swagger interface allows developers to:
- Explore available API endpoints.
- Inspect request and response schemas.
- Authenticate API requests.
- Execute API operations.
- Verify HTTP responses.

## 11. Development and Testing

During development, the following tools are used:

- **Swagger UI:** API testing and validation.
- **Mailpit:** Inspection of outgoing verification and authentication emails.
- **PostgreSQL:** Database management and validation.
- **MinIO:** QR code image storage.
- **ngrok:** Temporary public access to locally running services.

For local email testing, Mailpit's web interface is available at:

```text
http://127.0.0.1:8025
```

For development, ngrok can expose the local backend to external services when required.

Temporary ngrok URLs should not be treated as production domains.

## 12. Security Considerations

SNIP implements security controls at the backend level.

Important considerations include:

- Passwords must be stored using secure password hashing.
- Authentication tokens must be validated before protected operations.
- Authorization must be enforced by backend services, not only frontend visibility.
- Tenant ownership must be checked for tenant-scoped operations.
- Workspace membership must be validated before granting workspace access.
- Expired individual link shares must not grant access.
- Sensitive configuration must be maintained outside source control.

## 13. Future Enhancements

Potential future improvements include:

- Expanded role and permission management.
- Multi-factor authentication.
- Enhanced workspace analytics.
- Link access analytics and reporting.
- Improved administrative dashboards.
- Production deployment and domain integration.
- Advanced audit logging.

## 14. License

This project is developed as an application project. Licensing and redistribution terms can be defined according to the project's ownership and deployment requirements.

---

**SNIP – Smart Navigation and Information Platform**

A centralized, secure, and organized approach to workspace and link management.
