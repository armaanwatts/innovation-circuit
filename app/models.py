from datetime import datetime,timezone
from sqlalchemy.orm import DeclarativeBase,Mapped,mapped_column
from sqlalchemy import Boolean,DateTime,ForeignKey,Integer,String,Text,UniqueConstraint,Index

def utc(): return datetime.now(timezone.utc)
class Base(DeclarativeBase): pass
class User(Base):
 __tablename__='users'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 email:Mapped[str]=mapped_column(String(254),unique=True,index=True)
 name:Mapped[str]=mapped_column(String(160))
 pass_hash:Mapped[str]=mapped_column(Text)
 totp_secret:Mapped[str]=mapped_column(String(80))
 active:Mapped[bool]=mapped_column(Boolean,default=True)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
class Role(Base):
 __tablename__='roles'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 user_id:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'),index=True)
 role:Mapped[str]=mapped_column(String(40))
 scope_kind:Mapped[str]=mapped_column(String(20),default='society')
 scope_id:Mapped[str]=mapped_column(String(100),default='*')
 expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
class RoleDefinition(Base):
 __tablename__='role_definitions'
 key:Mapped[str]=mapped_column(String(40),primary_key=True)
 label:Mapped[str]=mapped_column(String(80),unique=True)
 description:Mapped[str]=mapped_column(String(250),default='')
 permissions_json:Mapped[str]=mapped_column(Text,default='[]')
 created_by:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)

class PermissionOverride(Base):
 __tablename__='permission_overrides'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 user_id:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'),index=True)
 capability:Mapped[str]=mapped_column(String(80))
 state:Mapped[str]=mapped_column(String(10))
 scope_kind:Mapped[str]=mapped_column(String(20),default='society')
 scope_id:Mapped[str]=mapped_column(String(100),default='*')
 expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 __table_args__=(UniqueConstraint('user_id','capability','scope_kind','scope_id'),)
class SessionToken(Base):
 __tablename__='sessions'
 token_hash:Mapped[str]=mapped_column(String(64),primary_key=True)
 user_id:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'))
 csrf_hash:Mapped[str]=mapped_column(String(64))
 expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
class Event(Base):
 __tablename__='events'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 slug:Mapped[str]=mapped_column(String(150),unique=True,index=True)
 title:Mapped[str]=mapped_column(String(200))
 category:Mapped[str]=mapped_column(String(80))
 start:Mapped[str]=mapped_column(String(40))
 end:Mapped[str]=mapped_column(String(40),default='')
 duration:Mapped[str]=mapped_column(String(80),default='')
 location:Mapped[str]=mapped_column(String(200),default='')
 venue:Mapped[str]=mapped_column(String(200),default='')
 mode:Mapped[str]=mapped_column(String(40),default='In person')
 capacity:Mapped[int]=mapped_column(Integer,default=40)
 visibility:Mapped[str]=mapped_column(String(20),default='public')
 eligibility:Mapped[str]=mapped_column(String(24),default='all')
 invitation_required:Mapped[bool]=mapped_column(Boolean,default=False)
 description:Mapped[str]=mapped_column(Text,default='')
 long:Mapped[str]=mapped_column(Text,default='')
 speaker:Mapped[str]=mapped_column(Text,default='')
 speaker_role:Mapped[str]=mapped_column(Text,default='')
 art:Mapped[str]=mapped_column(String(30),default='ai')
 glyph:Mapped[str]=mapped_column(String(12),default='✳')
 agenda_json:Mapped[str]=mapped_column(Text,default='[]')
 faqs_json:Mapped[str]=mapped_column(Text,default='[]')
 question:Mapped[str]=mapped_column(Text,default='')
 status:Mapped[str]=mapped_column(String(20),default='draft')
 division:Mapped[str]=mapped_column(String(80),default='general')
 created_by:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'))
 version:Mapped[int]=mapped_column(Integer,default=1)
 pending_json:Mapped[str]=mapped_column(Text,default='')
 published_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
class EventPerson(Base):
 __tablename__='event_people'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),index=True)
 kind:Mapped[str]=mapped_column(String(12))  # host or speaker
 position:Mapped[int]=mapped_column(Integer,default=0)
 name:Mapped[str]=mapped_column(String(160))
 designation:Mapped[str]=mapped_column(String(160),default='')
 organisation:Mapped[str]=mapped_column(String(160),default='')
 bio:Mapped[str]=mapped_column(Text,default='')
 photo_path:Mapped[str]=mapped_column(Text,default='')

class EventPeopleMigration(Base):
 __tablename__='event_people_migration'
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),primary_key=True)
 migrated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)

class EventMedia(Base):
 __tablename__='event_media'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),index=True)
 kind:Mapped[str]=mapped_column(String(12),default='gallery')
 caption:Mapped[str]=mapped_column(String(300),default='')
 alt_text:Mapped[str]=mapped_column(String(300),default='')
 file_path:Mapped[str]=mapped_column(Text)
 status:Mapped[str]=mapped_column(String(20),default='draft')
 uploaded_by:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'))
 consent_confirmed:Mapped[bool]=mapped_column(Boolean,default=False)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 published_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)

class TicketCategory(Base):
 __tablename__='ticket_categories'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),index=True)
 name:Mapped[str]=mapped_column(String(100))
 description:Mapped[str]=mapped_column(String(240),default='')
 price:Mapped[int]=mapped_column(Integer,default=0) # INR paise
 capacity:Mapped[int]=mapped_column(Integer,default=50)
 opens_at:Mapped[str]=mapped_column(String(40),default='')
 closes_at:Mapped[str]=mapped_column(String(40),default='')
 payment_method:Mapped[str]=mapped_column(String(12),default='manual') # manual or gateway
class OTP(Base):
 __tablename__='email_challenges'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 email:Mapped[str]=mapped_column(String(254),index=True)
 purpose:Mapped[str]=mapped_column(String(30))
 context:Mapped[str]=mapped_column(String(160))
 code_hash:Mapped[str]=mapped_column(String(64))
 expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 attempts:Mapped[int]=mapped_column(Integer,default=0)
 used:Mapped[bool]=mapped_column(Boolean,default=False)
class Proof(Base):
 __tablename__='email_proofs'
 token_hash:Mapped[str]=mapped_column(String(64),primary_key=True)
 email:Mapped[str]=mapped_column(String(254))
 context:Mapped[str]=mapped_column(String(160))
 expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
 used:Mapped[bool]=mapped_column(Boolean,default=False)
class Registration(Base):
 __tablename__='registrations'
 reference:Mapped[str]=mapped_column(String(32),primary_key=True)
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),index=True)
 ticket_id:Mapped[str]=mapped_column(String(36),ForeignKey('ticket_categories.id'))
 email:Mapped[str]=mapped_column(String(254),index=True)
 name:Mapped[str]=mapped_column(String(160))
 affiliation:Mapped[str]=mapped_column(String(180),default='')
 phone:Mapped[str]=mapped_column(String(45),default='')
 custom_answer:Mapped[str]=mapped_column(Text,default='')
 consent:Mapped[bool]=mapped_column(Boolean,default=False)
 consent_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 status:Mapped[str]=mapped_column(String(32))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 checked_in_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 payment_expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 payment_ref:Mapped[str]=mapped_column(String(100),default='')
 order_id:Mapped[str]=mapped_column(String(100),default='')
 __table_args__=(UniqueConstraint('event_id','email',name='uq_event_email'),)
class Invitation(Base):
 __tablename__='invitations'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),index=True)
 email:Mapped[str]=mapped_column(String(254))
 code_hash:Mapped[str]=mapped_column(String(64),unique=True)
 expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
 redeemed_by:Mapped[str]=mapped_column(String(32),default='')
class AttendanceSync(Base):
 __tablename__='attendance_sync'
 op_id:Mapped[str]=mapped_column(String(40),primary_key=True)
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'))
 user_id:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'))
 reference:Mapped[str]=mapped_column(String(32))
 result:Mapped[str]=mapped_column(String(40))
 at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
class Certificate(Base):
 __tablename__='certificates'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'))
 reference:Mapped[str]=mapped_column(String(32),ForeignKey('registrations.reference'))
 kind:Mapped[str]=mapped_column(String(50),default='Participation')
 status:Mapped[str]=mapped_column(String(20),default='draft')
 code:Mapped[str]=mapped_column(String(50),unique=True)
 issued_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 revoked_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 __table_args__=(UniqueConstraint('reference','kind'),)
class CertificateTemplate(Base):
 __tablename__='certificate_templates'
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),primary_key=True)
 filename:Mapped[str]=mapped_column(String(160))
 path:Mapped[str]=mapped_column(Text)
 name_y:Mapped[int]=mapped_column(Integer,default=52)
class CertificateFieldLayout(Base):
 __tablename__='certificate_field_layouts'
 event_id:Mapped[str]=mapped_column(String(36),ForeignKey('events.id'),primary_key=True)
 fields_json:Mapped[str]=mapped_column(Text,default='[]')

class CertificateFieldValues(Base):
 __tablename__='certificate_field_values'
 code:Mapped[str]=mapped_column(String(50),ForeignKey('certificates.code'),primary_key=True)
 values_json:Mapped[str]=mapped_column(Text,default='{}')

class CertificateIssuedArchive(Base):
 __tablename__='certificate_issued_archives'
 code:Mapped[str]=mapped_column(String(50),ForeignKey('certificates.code'),primary_key=True)
 pdf_path:Mapped[str]=mapped_column(Text)

class Audit(Base):
 __tablename__='audit_entries'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 actor_id:Mapped[str]=mapped_column(String(36))
 action:Mapped[str]=mapped_column(String(100))
 entity:Mapped[str]=mapped_column(String(180))
 detail:Mapped[str]=mapped_column(Text,default='')
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
class Notification(Base):
 __tablename__='notification_outbox'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 recipient:Mapped[str]=mapped_column(String(254))
 subject:Mapped[str]=mapped_column(String(200))
 body:Mapped[str]=mapped_column(Text)
 status:Mapped[str]=mapped_column(String(20),default='pending')
 attempts:Mapped[int]=mapped_column(Integer,default=0)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 sent_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
 last_error:Mapped[str]=mapped_column(Text,default='')
 dedupe_key:Mapped[str|None]=mapped_column(String(180),unique=True,nullable=True)
 next_retry_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)

class PaymentSession(Base):
 __tablename__='payment_sessions'
 token_hash:Mapped[str]=mapped_column(String(64),primary_key=True)
 reference:Mapped[str]=mapped_column(String(32),ForeignKey('registrations.reference'))
 expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
class LoginAttempt(Base):
 __tablename__='login_attempts'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 email:Mapped[str]=mapped_column(String(254),index=True)
 ip_hash:Mapped[str]=mapped_column(String(64),index=True)
 success:Mapped[bool]=mapped_column(Boolean,default=False)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)


class SiteContent(Base):
 __tablename__='site_content'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 kind:Mapped[str]=mapped_column(String(25),index=True)
 slug:Mapped[str]=mapped_column(String(150),index=True)
 status:Mapped[str]=mapped_column(String(20),default='draft')
 published_json:Mapped[str]=mapped_column(Text,default='{}')
 draft_json:Mapped[str]=mapped_column(Text,default='{}')
 updated_by:Mapped[str]=mapped_column(String(36))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 __table_args__=(UniqueConstraint('kind','slug',name='uq_site_kind_slug'),)

class PersonIdentity(Base):
 """Private account association; never an access grant or public account directory."""
 __tablename__='person_identities'
 profile_id:Mapped[str]=mapped_column(String(36),ForeignKey('site_content.id'),primary_key=True)
 username:Mapped[str]=mapped_column(String(150),unique=True,index=True)
 account_id:Mapped[str|None]=mapped_column(String(36),ForeignKey('users.id'),unique=True,nullable=True)

class StaffInvitation(Base):
 __tablename__='staff_invitations'
 id:Mapped[str]=mapped_column(String(36),primary_key=True)
 email:Mapped[str]=mapped_column(String(254),index=True)
 name:Mapped[str]=mapped_column(String(160))
 role:Mapped[str]=mapped_column(String(80))
 token_hash:Mapped[str]=mapped_column(String(128),unique=True,index=True)
 created_by:Mapped[str]=mapped_column(String(36))
 secret:Mapped[str]=mapped_column(String(64),default='')
 attempts:Mapped[int]=mapped_column(Integer,default=0)
 status:Mapped[str]=mapped_column(String(20),default='pending')
 notification_id:Mapped[str]=mapped_column(String(36),default='')
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utc)
 expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
