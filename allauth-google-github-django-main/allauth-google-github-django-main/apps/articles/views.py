from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from .models import Article, Comment, Like

def article_list(request):
    articles = Article.objects.all()
    return render(request, 'articles/list.html', {'articles': articles})

def article_detail(request, pk):
    article = get_object_or_404(Article, pk=pk)
    return render(request, 'articles/detail.html', {'article': article})

@login_required
def add_comment(request, pk):
    if request.method == "POST":
        article = get_object_or_404(Article, pk=pk)
        Comment.objects.create(
            article=article,
            author=request.user,
            text=request.POST.get('text')
        )
    return redirect('article_detail', pk=pk)

@login_required
def toggle_like(request, pk):
    article = get_object_or_404(Article, pk=pk)
    like_qs = Like.objects.filter(article=article, user=request.user)
    if like_qs.exists():
        like_qs.delete()
    else:
        Like.objects.create(article=article, user=request.user)
    return redirect('article_detail', pk=pk)