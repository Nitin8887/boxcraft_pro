from django import forms
from django.contrib.auth.forms import AuthenticationForm
from .models import User


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        widget=forms.TextInput(attrs={"class": "form-input", "placeholder": "Username", "autofocus": True})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"class": "form-input", "placeholder": "Password"})
    )


class RegisterForm(forms.ModelForm):
    name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-input", "placeholder": "Full Name"}),
        label="Full Name",
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-input", "placeholder": "your@email.com"}),
        label="Email Address",
    )
    password = forms.CharField(
        min_length=6,
        widget=forms.PasswordInput(attrs={"class": "form-input", "placeholder": "Password (min 6 chars)"}),
    )

    class Meta:
        model = User
        fields = ["username", "name", "email", "password"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-input", "placeholder": "Choose a username"}),
        }

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["name"]
        user.email = self.cleaned_data["email"]
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class ProfileForm(forms.ModelForm):
    current_password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-input", "placeholder": "Current Password"}),
    )
    new_password = forms.CharField(
        required=False,
        min_length=6,
        widget=forms.PasswordInput(attrs={"class": "form-input", "placeholder": "New Password (min 6 chars)"}),
    )

    class Meta:
        model = User
        fields = ["first_name"]
        labels = {"first_name": "Full Name"}
        widgets = {
            "first_name": forms.TextInput(attrs={"class": "form-input", "placeholder": "Full Name"}),
        }
