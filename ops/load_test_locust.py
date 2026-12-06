from locust import HttpUser, task, between
class StorefrontVisitor(HttpUser):
    wait_time=between(1,3)
    @task(5)
    def browse_products(self):
        self.client.get("/api/v1/storefront/products")
    @task(2)
    def browse_categories(self):
        self.client.get("/api/v1/storefront/categories")
    @task(1)
    def storefront_config(self):
        self.client.get("/api/v1/storefront/config")
