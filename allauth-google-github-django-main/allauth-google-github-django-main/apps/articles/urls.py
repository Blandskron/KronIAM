from django.urls import path
from . import views

urlpatterns = [
    path('', views.article_list, name='article_list'),
    path('article/<int:pk>/', views.article_detail, name='article_detail'),
    path('article/<int:pk>/comment/', views.add_comment, name='add_comment'),
    path('article/<int:pk>/like/', views.toggle_like, name='toggle_like'),
]