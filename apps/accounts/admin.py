from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm
from apps.accounts.models import (
    User,
    PartnerDocument,
    DocumentsPendingLead,
    DocumentsPendingLeadNote,
    DocumentsPendingLeadStatusHistory
)

class CustomUserChangeForm(UserChangeForm):
    password = forms.CharField(
        label="Password",
        required=False,
        widget=forms.PasswordInput(attrs={'placeholder': 'Leave blank to keep current password'}),
        help_text="Enter a new password here to update and hash it automatically. (Leave blank to keep current password)."
    )

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get("password")
        if password:
            user.set_password(password)
        if commit:
            user.save()
        return user


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    form = CustomUserChangeForm
    list_display = ('username', 'email', 'phone', 'role', 'business_state', 'business_city', 'partner_approval_status', 'status', 'is_staff')
    list_filter = ('role', 'partner_approval_status', 'business_state', 'business_city', 'status', 'is_staff', 'is_active')
    search_fields = ('username', 'email', 'phone', 'agency_name', 'business_state', 'business_city')
    fieldsets = UserAdmin.fieldsets + (
        ('Additional Info', {'fields': ('phone', 'role', 'status', 'email_verified', 'phone_verified', 'avatar', 'agency_name', 'bio')}),
        ('Real Estate Partner Details', {'fields': ('business_address', 'business_state', 'business_city', 'business_locality', 'business_pincode', 'partner_approval_status', 'partner_rejection_reason', 'declaration_accepted', 'declaration_accepted_at')}),
    )
    actions = ['reset_passwords_to_default']

    @admin.action(description='Reset passwords of selected users to AdminPassword123!')
    def reset_passwords_to_default(self, request, queryset):
        count = queryset.count()
        for user in queryset:
            user.set_password('AdminPassword123!')
            user.save()
        self.message_user(request, f"Successfully reset passwords for {count} user(s) to 'AdminPassword123!'.")

@admin.register(PartnerDocument)
class PartnerDocumentAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'document_type', 'verification_status', 'uploaded_at')
    list_filter = ('verification_status', 'document_type')
    search_fields = ('user__email', 'user__username', 'original_filename')

@admin.register(DocumentsPendingLead)
class DocumentsPendingLeadAdmin(admin.ModelAdmin):
    list_display = ('lead_id', 'full_name', 'mobile_number', 'email_address', 'agency_name', 'city_name', 'email_verified', 'status', 'created_at')
    list_filter = ('status', 'email_verified', 'created_at')
    search_fields = ('lead_id', 'full_name', 'email_address', 'mobile_number', 'city_name', 'agency_name')
    ordering = ('-created_at',)

@admin.register(DocumentsPendingLeadNote)
class DocumentsPendingLeadNoteAdmin(admin.ModelAdmin):
    list_display = ('id', 'lead', 'author', 'created_at')
    search_fields = ('lead__lead_id', 'lead__full_name', 'note_text')

@admin.register(DocumentsPendingLeadStatusHistory)
class DocumentsPendingLeadStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ('id', 'lead', 'old_status', 'new_status', 'updated_by', 'created_at')
    search_fields = ('lead__lead_id', 'lead__full_name')
