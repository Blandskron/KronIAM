# 🚀 Blandskron: IAM & Blog Project (Django + OAuth 2.0)

Este proyecto es una implementación de un sistema de gestión de identidad (IAM) y una plataforma de artículos desarrollada en **Django**. Permite a los usuarios autenticarse mediante cuentas locales o proveedores sociales (**Google** y **GitHub**) para interactuar con contenido.



## 🛠️ Arquitectura del Proyecto
El proyecto está organizado en un esquema de **Monolito Modular**, separando la lógica de identidad de la lógica de negocio:

* **`apps/authentication`**: Encargada del manejo de perfiles, integración con `django-allauth` y vistas de usuario.
* **`apps/articles`**: Gestiona el ciclo de vida de los artículos, comentarios y el sistema de "Likes".
* **`config/`**: Contenedor de la configuración global, variables de entorno y rutas principales.

---

## 📋 Características Principales
* **Autenticación Híbrida**: Login tradicional (Email/Password) y Social (Google/GitHub).
* **Gestión de Sesiones**: Uso de `AccountMiddleware` para persistencia de usuario.
* **Interacción Protegida**: Solo usuarios autenticados pueden comentar o dar "Like".
* **Diseño Responsive**: Interfaz limpia sin dependencias de frameworks externos (Pure CSS).
* **Seguridad**: Manejo de credenciales mediante variables de entorno (`.env`).

---

## 🔧 Instalación y Configuración

### 1. Clonar y preparar entorno
```bash
# Crear entorno virtual
python -m venv venv
source venv/bin/activate  # En Windows: venv\Scripts\activate

# Instalar dependencias
pip install django django-allauth python-dotenv
```

### 2. Variables de Entorno
Crea un archivo `.env` en la raíz con el siguiente formato:
```env
SECRET_KEY=tu_secret_key_de_django
DEBUG=True

GOOGLE_CLIENT_ID=tu_id_de_google
GOOGLE_SECRET=tu_secreto_de_google

GITHUB_CLIENT_ID=tu_id_de_github
GITHUB_SECRET=tu_secreto_de_github
```

### 3. Base de Datos y Superusuario
```bash
python manage.py makemigrations articles authentication
python manage.py migrate
python manage.py createsuperuser
```

---

## 🌐 Configuración de Proveedores (OAuth 2.0)

### **Google Cloud Console**
* **Origen JavaScript**: `http://127.0.0.1:8000`
* **URI de Redireccionamiento**: `http://127.0.0.1:8000/accounts/google/login/callback/`

### **GitHub Developer Settings**
* **Homepage URL**: `http://127.0.0.1:8000`
* **Authorization callback URL**: `http://127.0.0.1:8000/accounts/github/login/callback/`

> **Importante**: En el Django Admin (`/admin/sites/`), asegúrate de que el sitio con ID 1 tenga el dominio `127.0.0.1:8000`.

---

## 📂 Estructura de Archivos
```text
.
├── apps/
│   ├── articles/         # Modelos de Articulo, Comentario y Like
│   └── authentication/   # Lógica de perfiles y personalización de Allauth
├── config/               # Configuración central (settings.py, urls.py)
├── templates/            # Sobreescritura de plantillas (account, socialaccount)
├── .env                  # Secretos (No subir a Git)
└── manage.py
```

---

## 📝 Uso del Proyecto
1.  Inicia el servidor: `python manage.py runserver`.
2.  Ve a `http://127.0.0.1:8000/` para ver los artículos.
3.  Usa el botón **Login** para entrar con tu cuenta de desarrollador.
4.  ¡Prueba a dar Like y dejar un comentario en el artículo de ejemplo!
