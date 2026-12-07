from django.db.models import Q
from django.views.generic import DetailView, ListView
from .models import Category, Product
from .selectors import product_detail_data


class ProductListView(ListView):
    model = Product
    template_name = "products/product_list.html"
    context_object_name = "products"
    paginate_by = 15

    def get_queryset(self):
        queryset = Product.objects.with_category().with_stock()
        query = self.request.GET.get("q", "").strip()

        if query:
            queryset = queryset.filter(
                Q(name__icontains=query) | Q(sku__icontains=query)
            )

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["breadcrumb_title"] = "Productos"
        context["categories"] = Category.objects.active()
        context["search_query"] = self.request.GET.get("q", "").strip()
        return context


class ProductDetailView(DetailView):
    model = Product
    template_name = "products/product_detail.html"
    context_object_name = "product"
    queryset = Product.objects.with_stock()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(product_detail_data(self.object, recent_limit=10))
        return context
