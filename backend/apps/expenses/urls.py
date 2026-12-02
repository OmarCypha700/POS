from rest_framework.routers import SimpleRouter

from .api.views import ExpenseCategoryViewSet, ExpenseViewSet

router = SimpleRouter(trailing_slash=False)
router.register("expense-categories", ExpenseCategoryViewSet, basename="expense-category")
router.register("expenses", ExpenseViewSet, basename="expense")
urlpatterns = router.urls
