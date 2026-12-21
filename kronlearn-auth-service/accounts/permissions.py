# Copyright (c) 2025 Blandskron SpA
# SPDX-License-Identifier: MIT

"""
Permiso personalizado: IsAdminGroup.

Restringe el acceso únicamente a usuarios autenticados que pertenezcan
al grupo `admin` en el modelo `Group` de Django.

Uso típico:
    - Decorar views sensibles donde solo usuarios administradores
      (definidos por grupo, no solo por flag `is_staff`) deben tener acceso.

Ventajas:
    - Desacopla la lógica de permisos del flag `is_staff` o `is_superuser`.
    - Permite gestionar roles dinámicamente desde la tabla de grupos.
"""

from rest_framework.permissions import BasePermission


class IsAdminGroup(BasePermission):
    """Permite acceso solo a usuarios autenticados en el grupo admin."""

    def has_permission(self, request, view):
        """
        Retorna True si el usuario:
            1. Está autenticado.
            2. Pertenece al grupo `admin` (case-insensitive).
        """
        return (
            request.user
            and request.user.is_authenticated
            and request.user.groups.filter(name__iexact="admin").exists()
        )
