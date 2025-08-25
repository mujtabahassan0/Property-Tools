# PropertyTools AI Backend

PropertyTools AI is a comprehensive property management system built with Django and Django Rest Framework. This backend provides APIs for property management, lease management, transaction tracking, and more.

## Features

- **Authentication System**: User registration, login, and JWT authentication
- **Account Management**: Create, update, and manage user accounts and bank details
- **Property Management**: List, create, and manage properties with document processing
- **Lease Management**: Create and manage leases with document approval workflows
- **Transaction Management**: Track and process property-related transactions
- **Document Processing**: Upload, scan, approve, and reject various property documents

## Prerequisites

- Python 3.8+
- pip (Python package manager)
- Git
- PostgreSQL (recommended for production)
- Docker (optional, for containerized deployment)

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/PropertyTools-ai/propertytoolsai.git
cd propertytoolsai
```

### 2. Create a virtual environment

```bash
# Windows
python -m venv venv
venv\Scripts\activate

# macOS/Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Environment Variables

Create a `.env` file in the project root directory with the following variables:

```
DEBUG=True
SECRET_KEY=your_secret_key_here
DATABASE_URL=postgres://user:password@localhost:5432/propertytoolsai
ALLOWED_HOSTS=localhost,127.0.0.1
```

For production environments, make sure to set `DEBUG=False` and update `ALLOWED_HOSTS` accordingly.

### 5. Database Setup

#### Using PostgreSQL

```bash
python manage.py makemigrations
# Run migrations
python manage.py migrate
```

### 6. Create a superuser

```bash
python manage.py createsuperuser
```

## Running the Server

### Development Server

```bash
python manage.py runserver
```

The API will be available at http://127.0.0.1:8000/

### Docker Deployment with Nginx

The project includes Docker and Nginx configuration for easy deployment with HTTPS.

#### 1. Generate SSL Certificates

For development, you can generate self-signed certificates:

```bash
# Make the script executable
chmod +x generate-ssl-certs.sh

# Generate self-signed certificates
./generate-ssl-certs.sh
```

For production, use certificates from a trusted Certificate Authority like Let's Encrypt.

#### 2. Using Docker Compose with AWS RDS and Nginx

```bash
# Copy the example environment file
cp .env.example .env

# Edit the .env file with your AWS RDS configuration
nano .env
```

Update the following variables in your .env file with your AWS RDS details:
```
DB_NAME=your_database_name
DB_USER=your_rds_username
DB_PASSWORD=your_rds_password
DB_HOST=database-staging.c9i8ciwowisy.us-east-2.rds.amazonaws.com
DB_PORT=5432
```

Then build and start the containers:
```bash
docker-compose up -d --build
```

The application will be available at:
- HTTP: http://your-server-ip (redirects to HTTPS)
- HTTPS: https://your-server-ip

### Production Deployment on EC2 with AWS RDS

1. Launch an EC2 instance with Amazon Linux 2023, Ubuntu, or another Linux distribution
2. Install Docker and Docker Compose on the instance
3. Clone the repository or copy the project files to the instance
4. Configure your `.env` file with production settings including AWS RDS details
5. Generate SSL certificates or obtain them from a certificate authority
6. Set up the included Nginx configuration for HTTPS
7. Run the application using Docker Compose:

```bash
docker-compose down
docker system prune -f
docker-compose up --build -d
```

6. Set up a reverse proxy like Nginx to serve the application with HTTPS
7. Configure security groups to ensure the EC2 instance can access the RDS database

#### Security Considerations for AWS Deployment:

1. Configure RDS security groups to only allow connections from your EC2 instance
2. Use environment variables for all sensitive information
3. Consider using AWS Secrets Manager for storing database credentials
4. Enable HTTPS for all public endpoints using AWS Certificate Manager

## Project Structure

```
propertytoolsai/
├── authentication/    # Authentication app with login, signup functionality
├── accounts/          # Account and bank account management
├── property/          # Property management functionality
├── lease/             # Lease management functionality
├── transactions/      # Transaction management functionality
├── docs/              # Documentation files
├── requirements.txt   # Python dependencies
├── Dockerfile         # Docker configuration
├── docker-compose.yml # Docker Compose configuration
└── manage.py          # Django management script
```

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Contact

Project Link: [https://github.com/PropertyTools-ai/propertytoolsai](https://github.com/PropertyTools-ai/propertytoolsai)