import json
import uuid
import datetime
from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone


class User(AbstractUser):
    is_disabled = models.BooleanField(default=False)
    is_approved = models.BooleanField(default=True)

    def __str__(self):
        return self.username

    @property
    def is_admin(self):
        return self.username == "admin" or self.is_staff


class PaperRate(models.Model):
    bf = models.FloatField(help_text="Burst Factor value")
    gsm = models.FloatField(help_text="GSM value")
    rate_per_kg = models.FloatField(help_text="Rate per kg in ₹")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["bf", "gsm"]
        unique_together = [["bf", "gsm"]]

    def __str__(self):
        return f"BF={self.bf}, GSM={self.gsm} → ₹{self.rate_per_kg}/kg"


class CostSettings(models.Model):
    waste_percent = models.FloatField(default=3.0)
    conversion_cost_per_kg = models.FloatField(default=9.0)
    overhead_charges = models.FloatField(default=0.0)
    profit_percent = models.FloatField(default=15.0)
    tax_percent = models.FloatField(default=12.0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Cost Settings"
        verbose_name_plural = "Cost Settings"

    def __str__(self):
        return "Global Cost Settings"

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Quotation(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="quotations")
    quotation_number = models.CharField(max_length=50, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    box_name = models.CharField(max_length=200, default="")
    length = models.FloatField(default=0)
    width = models.FloatField(default=0)
    height = models.FloatField(default=0)
    ply_count = models.IntegerField(default=5)
    number_of_ups = models.IntegerField(default=1)

    layers_json = models.TextField(default="[]")
    cost_inputs_json = models.TextField(default="{}")
    sheet_calc_json = models.TextField(default="{}")
    cost_calc_json = models.TextField(default="{}")

    quantity = models.IntegerField(default=1)

    customer_name = models.CharField(max_length=200, blank=True, default="")
    customer_company = models.CharField(max_length=200, blank=True, default="")
    customer_address = models.TextField(blank=True, default="")
    customer_phone = models.CharField(max_length=50, blank=True, default="")
    customer_email = models.EmailField(blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.quotation_number} — {self.box_name}"

    @property
    def layers(self):
        return json.loads(self.layers_json)

    @layers.setter
    def layers(self, val):
        self.layers_json = json.dumps(val)

    @property
    def cost_inputs(self):
        return json.loads(self.cost_inputs_json)

    @cost_inputs.setter
    def cost_inputs(self, val):
        self.cost_inputs_json = json.dumps(val)

    @property
    def sheet_calc(self):
        return json.loads(self.sheet_calc_json)

    @sheet_calc.setter
    def sheet_calc(self, val):
        self.sheet_calc_json = json.dumps(val)

    @property
    def cost_calc(self):
        return json.loads(self.cost_calc_json)

    @cost_calc.setter
    def cost_calc(self, val):
        self.cost_calc_json = json.dumps(val)

    @property
    def box_price_with_tax(self):
        return self.cost_calc.get("boxPriceWithTax", 0)


class PasswordResetToken(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reset_tokens")
    token = models.UUIDField(default=uuid.uuid4, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Reset token for {self.user.username}"

    def is_valid(self):
        return not self.used and timezone.now() < self.expires_at

    @classmethod
    def create_for_user(cls, user, hours=24):
        cls.objects.filter(user=user, used=False).update(used=True)
        expires = timezone.now() + datetime.timedelta(hours=hours)
        return cls.objects.create(user=user, expires_at=expires)
