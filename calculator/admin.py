from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User, Quotation

admin.site.register(User, UserAdmin)
admin.site.register(Quotation)
