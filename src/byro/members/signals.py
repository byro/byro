import django.dispatch

new_member_mail_information = django.dispatch.Signal()
"""
Receives the member as signal. Response will be added to the email
welcoming the member. Sent whenever a welcome email is created: when a member
with an email address is added, and when a welcome email is created again
from the member's "Operations" tab. Receivers are called with the configured
language of the association active, the language the mail is written in.
Empty responses are skipped. If a receiver raises an exception, no welcome
email is created; when a member is being added, adding the member fails as
well.
"""
new_member_office_mail_information = django.dispatch.Signal()
"""
Receives the new member as signal. Response will be added to the email
notifying the office about the new member.
"""
new_member = django.dispatch.Signal()
"""
Receives the new member as signal. If an exception is raised, the error
message will be displayed in the frontend as a warning.
"""
leave_member_mail_information = django.dispatch.Signal()
"""
Receives the leaving member as signal. Response will be added to the email
confirming termination to the member.
"""
leave_member_office_mail_information = django.dispatch.Signal()
"""
Receives the leaving member as signal. Response will be added to the email
notifying the office about the termination of the member.
"""
leave_member = django.dispatch.Signal()
"""
Receives the new member as signal. If an exception is raised, the error
message will be displayed in the frontend as a warning.
"""
update_member = django.dispatch.Signal()
"""
If a member is updated via the office form collection at members/view/{id}/data.
The signal receives the request, and the form_list as parameters. The changes
will already have been saved at this point.
"""
