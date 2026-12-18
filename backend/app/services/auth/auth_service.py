"""
Authentication service for user registration, login, and token management.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
from uuid import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from loguru import logger
from app.core.tokens import hash_token, new_token
from app.models.user import User, PasswordResetToken, EmailVerificationToken
from app.services.auth import sessions
from app.services.email.email_service import email_service
from app.services.tenancy import memberships

from app.core.security import (
    verify_password,
    get_password_hash,
    create_access_token,
    validate_password_strength,
    validate_email
)
from app.core.config import settings


_DUMMY_PASSWORD_HASH = get_password_hash("timing-equalizer-not-a-real-password")


class AuthService:
    """Service for handling authentication operations."""

    async def register_user(
        self,
        email: str,
        username: str,
        password: str,
        full_name: Optional[str],
        ip_address: Optional[str],
        db: AsyncSession,
        organization_id: Optional[UUID] = None,
        role: str = "user",
    ) -> Tuple[bool, Optional[User], Optional[str]]:
        """
        Register a new user.
        
        Args:
            email: User email
            username: Username
            password: Plain password
            full_name: Full name (optional)
            ip_address: IP address of requester
            db: Database session
            organization_id: Organization the person joins. Required: there is no
                default organization to fall back to.
            
        Returns:
            Tuple of (success, user, error_message)
        """
        from app.models.organization import Organization
        
        # Validate email
        if not validate_email(email):
            return False, None, "Invalid email format"
        
        # Validate password strength
        is_strong, error = validate_password_strength(password)
        if not is_strong:
            return False, None, error
        
        # Check if email already exists
        result = await db.execute(
            select(User).where(User.email == email)
        )
        if result.scalar_one_or_none():
            return False, None, "Email already registered"
        
        # Check if username already exists
        result = await db.execute(
            select(User).where(User.username == username)
        )
        if result.scalar_one_or_none():
            return False, None, "Username already taken"
        
        # Every person belongs to an organization chosen by the caller (an
        # invitation, or a new self-serve organization). Never a fallback.
        if organization_id is None:
            return False, None, "An organization is required to register"
        else:
            # Verify organization exists
            org_result = await db.execute(
                select(Organization).where(Organization.id == organization_id)
            )
            org = org_result.scalar_one_or_none()
            
            if not org:
                return False, None, "Invalid organization"
            
            if not org.is_active:
                return False, None, "Organization is not active"
        
        # Create user
        try:
            user = User(
                email=email.lower(),
                username=username,
                hashed_password=get_password_hash(password),
                full_name=full_name,
                role=role,
                is_active=True,
                is_verified=False,
                organization_id=organization_id,  # legacy column, see User
                preferences={
                    "theme": "light",
                    "language": "en",
                    "notifications": True
                }
            )
            
            db.add(user)
            await db.flush()
            await memberships.add(db, user=user, organization_id=organization_id, role=role)
            await db.commit()
            await db.refresh(user)

            await self.send_verification_email(
                user_id=user.id,
                email=user.email,
                username=user.username,
                ip_address=ip_address,
                db=db
            )
            
            logger.info(f"New user registered: {user.id} (org: {organization_id})")
            
            return True, user, None
            
        except Exception as e:
            await db.rollback()
            logger.error(f"User registration failed: {str(e)}")
            return False, None, "Registration failed. Please try again."
    
    async def authenticate_user(
        self,
        email: str,
        password: str,
        db: AsyncSession
    ) -> Tuple[bool, Optional[User], Optional[str]]:
        """
        Authenticate user with email and password.
        
        Args:
            email: User email
            password: Plain password
            db: Database session
            
        Returns:
            Tuple of (success, user, error_message)
        """
        result = await db.execute(select(User).where(User.email == email.lower()))
        user = result.scalar_one_or_none()
        
        if not user:
            # Spend the same bcrypt time as a real check so response timing
            # does not reveal which emails have accounts.
            verify_password(password, _DUMMY_PASSWORD_HASH)
            return False, None, "Invalid email or password"

        # Verify password
        if not verify_password(password, user.hashed_password):
            return False, None, "Invalid email or password"

        # Check if account is active
        if not user.is_active:
            return False, None, "Account is deactivated"

        # Somewhere to act in: a usable membership (said only after the
        # password matched, so it reveals nothing about the account).
        if not user.is_platform():
            _, problem = await memberships.landing(db, user)
            if problem is not None:
                return False, None, problem.message
        
        # Update last login
        user.last_login = datetime.now(timezone.utc)
        await db.commit()
        
        logger.info(f"User authenticated: {user.id}")
        
        return True, user, None
    
    async def acting_organization(self, user: User, db: AsyncSession,
                                  wanted: Optional[UUID] = None) -> Tuple[Optional[UUID], Optional[str]]:
        """The organization a new access token acts in: ``wanted`` if usable, else where the person lands.

        Returns (organization id, None), or (None, why) when there is none.
        Platform staff act in none and that is not a problem.
        """
        if user.is_platform():
            return None, None
        if wanted is not None:
            membership, organization = await memberships.find(db, user.id, wanted)
            if memberships.problem_with(membership, organization) is None:
                return organization.id, None
        landed, problem = await memberships.landing(db, user)
        if landed is None:
            return None, problem.message
        return landed[1].id, None

    def _access_token(self, user: User, organization_id: Optional[UUID]) -> str:
        """An access token acting in ``organization_id``. The role is not in it: it is read from the membership on every request."""
        return create_access_token(data={
            "sub": str(user.id),
            "email": user.email,
            "organization_id": str(organization_id) if organization_id else None,
        })

    async def create_tokens(
        self,
        user: User,
        db: AsyncSession,
        user_agent: Optional[str] = None,
        ip_address: Optional[str] = None,
        organization_id: Optional[UUID] = None,
    ) -> dict:
        """An access token for ``user``, acting in ``organization_id`` or where they land, and a new session.

        The access token names the organization the person acts in; the
        session (``"session"``, an ``sessions.Issued`` the endpoint sets as
        the refresh cookie) belongs to the account. The organization becomes
        the one they land in next time.
        """
        acting, problem = await self.acting_organization(user, db, organization_id)
        if problem is not None:
            raise PermissionError(problem)
        if acting is not None:
            user.last_organization_id = acting
        access_token = self._access_token(user, acting)
        session = sessions.start(db, user.id, user_agent=user_agent, ip_address=ip_address)
        await db.commit()

        from app.services.auth.principals import describe, resolve

        return {
            "access_token": access_token,
            "token_type": "bearer",
            "expires_in": settings.access_token_expire_minutes * 60,
            # Not part of the response body: the endpoint puts it in the cookie.
            "session": session,
            "user": await describe(db, await resolve(db, user, acting)),
        }

    async def switch_organization(self, user: User, organization_id: UUID, db: AsyncSession) -> dict:
        """A new access token acting in ``organization_id``; refused unless the person's membership there is usable."""
        from app.services.auth.principals import describe, resolve

        membership, organization = await memberships.find(db, user.id, organization_id)
        problem = memberships.problem_with(membership, organization)
        if problem is not None:
            raise PermissionError(problem.message)
        user.last_organization_id = organization.id
        await db.commit()
        return {
            "access_token": self._access_token(user, organization.id),
            "token_type": "bearer",
            "expires_in": settings.access_token_expire_minutes * 60,
            "user": await describe(db, await resolve(db, user, organization.id)),
        }
    
    async def refresh_access_token(
        self,
        refresh_token_str: str,
        db: AsyncSession,
        organization_id: Optional[UUID] = None,
        user_agent: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> Tuple[bool, Optional[dict], Optional[str]]:
        """A new access token for the session ``refresh_token_str`` belongs to, and the session's next token.

        Returns (success, tokens, error). ``tokens["session"]`` is the
        successor to set as the cookie, or None when the browser already
        holds it (see ``sessions.GRACE``). Nothing is rotated when the refresh
        is refused, except a reused token, whose whole session ends.
        """
        try:
            refreshed = await sessions.rotate(db, refresh_token_str, user_agent=user_agent, ip_address=ip_address)
        except sessions.RefreshRefused as exc:
            if exc.reused:
                from app.services.tenancy import audit

                await audit.record_independent(
                    audit.Action.SESSION_REUSE_DETECTED, outcome="failure",
                    target_type="user", target_id=exc.user_id,
                )
            return False, None, str(exc)

        user = (await db.execute(select(User).where(User.id == refreshed.user_id))).scalar_one_or_none()
        if not user or not user.is_active:
            await db.rollback()
            return False, None, "User not found or inactive"

        # The organization the tab was acting in, if the person may still act
        # there; otherwise where they land (the app notices the change). No
        # usable membership at all ends the session, so a refresh cannot
        # outlive a suspension, deactivation or end date.
        acting, problem = await self.acting_organization(user, db, organization_id)
        if problem is not None:
            await db.rollback()
            return False, None, problem
        access_token = self._access_token(user, acting)
        await db.commit()

        return True, {
            "access_token": access_token,
            "token_type": "bearer",
            "expires_in": settings.access_token_expire_minutes * 60,
            "organization_id": str(acting) if acting else None,
            "session": refreshed.successor,
        }, None

    async def update_user_profile(
        self,
        user_id: UUID,
        full_name: Optional[str],
        avatar_url: Optional[str],
        preferences: Optional[dict],
        metadata: Optional[dict],
        db: AsyncSession
    ) -> Tuple[bool, Optional[User], Optional[str]]:
        """
        Update user profile information.
        
        Args:
            user_id: User ID
            full_name: New full name
            avatar_url: New avatar URL
            preferences: User preferences
            metadata: User metadata
            db: Database session
            
        Returns:
            Tuple of (success, user, error_message)
        """
        result = await db.execute(
            select(User).where(User.id == user_id)
        )
        user = result.scalar_one_or_none()
        
        if not user:
            return False, None, "User not found"
        
        try:
            if full_name is not None:
                user.full_name = full_name
            
            if avatar_url is not None:
                user.avatar_url = avatar_url
            
            if preferences is not None:
                user.preferences.update(preferences)
            
            if metadata is not None:
                user.user_metadata.update(metadata)
            
            user.updated_at = datetime.now(timezone.utc)
            
            await db.commit()
            await db.refresh(user)
            
            logger.info(f"Profile updated for user {user.id}")
            
            return True, user, None
            
        except Exception as e:
            await db.rollback()
            logger.error(f"Profile update failed: {str(e)}")
            return False, None, "Profile update failed"
    
    async def change_password(
        self,
        user_id: UUID,
        current_password: str,
        new_password: str,
        db: AsyncSession,
        keep_session: Optional[UUID] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Change user password. Every other session of the account is signed
        out; ``keep_session`` (the family of the session making the change)
        stays signed in.
        
        Args:
            user_id: User ID
            current_password: Current password
            new_password: New password
            db: Database session
            
        Returns:
            Tuple of (success, error_message)
        """
        # Get user
        result = await db.execute(
            select(User).where(User.id == user_id)
        )
        user = result.scalar_one_or_none()
        
        if not user:
            return False, "User not found"
        
        # Verify current password
        if not verify_password(current_password, user.hashed_password):
            return False, "Current password is incorrect"
        
        # Validate new password
        is_strong, error = validate_password_strength(new_password)
        if not is_strong:
            return False, error
        
        try:
            user.hashed_password = get_password_hash(new_password)
            user.updated_at = datetime.now(timezone.utc)
            await sessions.end_all(db, user.id, keep_family=keep_session)

            await db.commit()

            logger.info(f"Password changed for user {user.id}")
            
            return True, None
            
        except Exception as e:
            await db.rollback()
            logger.error(f"Password change failed: {str(e)}")
            return False, "Password change failed"

    async def request_password_reset(
        self,
        email: str,
        ip_address: Optional[str],
        db: AsyncSession
    ) -> Tuple[bool, Optional[str]]:
        """
        Request password reset - generates token and sends email.

        Args:
            email: User's email address
            ip_address: IP address of requester
            db: Database session

        Returns:
            Tuple of (success, error_message)
        """
        result = await db.execute(
            select(User).where(User.email == email.lower())
        )
        user = result.scalar_one_or_none()

        if not user:
            logger.warning("Password reset requested for an address with no account")
            return True, None

        if not user.is_active:
            return False, "Account is deactivated"

        try:
            reset_token = new_token()
            
            expires_at = datetime.now(timezone.utc) + timedelta(
                minutes=settings.password_reset_token_expire_minutes
            )

            token_entry = PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(reset_token),
                expires_at=expires_at,
                ip_address=ip_address
            )

            db.add(token_entry)
            await db.commit()

            email_sent = email_service.send_password_reset_email(
                to_email=user.email,
                reset_token=reset_token,
                username=user.username
            )

            if not email_sent:
                logger.error(f"Failed to send password reset email to user {user.id}")
                return False, "Failed to send reset email. Please try again."

            logger.info(f"Password reset email sent to user {user.id}")
            return True, None

        except Exception as e:
            await db.rollback()
            logger.error(f"Password reset request failed: {str(e)}")
            return False, "Failed to process password reset request"

    async def verify_reset_token(
        self,
        token: str,
        db: AsyncSession
    ) -> Tuple[bool, Optional[UUID], Optional[str]]:
        """
        Verify password reset token.

        Args:
            token: Reset token string
            db: Database session

        Returns:
            Tuple of (is_valid, user_id, error_message)
        """
        result = await db.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == hash_token(token),
                PasswordResetToken.used == False
            )
        )
        reset_token = result.scalar_one_or_none()

        if not reset_token:
            return False, None, "Invalid or expired reset token"

        if reset_token.expires_at < datetime.now(timezone.utc):
            return False, None, "Reset token has expired"

        result = await db.execute(
            select(User).where(User.id == reset_token.user_id)
        )
        user = result.scalar_one_or_none()

        if not user or not user.is_active:
            return False, None, "User not found or inactive"

        return True, user.id, None

    async def reset_password(
        self,
        token: str,
        new_password: str,
        db: AsyncSession
    ) -> Tuple[bool, Optional[str]]:
        """
        Reset password using reset token.

        Args:
            token: Reset token string
            new_password: New password
            db: Database session

        Returns:
            Tuple of (success, error_message)
        """
        is_strong, password_error = validate_password_strength(new_password)
        if not is_strong:
            return False, password_error

        # Used up in the same statement that checks it, so two requests with
        # the same link cannot both reset the password.
        user_id = (await db.execute(
            update(PasswordResetToken)
            .where(PasswordResetToken.token_hash == hash_token(token),
                   PasswordResetToken.used.is_(False),
                   PasswordResetToken.expires_at > datetime.now(timezone.utc))
            .values(used=True)
            .returning(PasswordResetToken.user_id)
        )).scalar_one_or_none()
        if user_id is None:
            await db.rollback()
            return False, "Invalid or expired reset token"

        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not user or not user.is_active:
            await db.rollback()
            return False, "User not found or inactive"

        try:
            user.hashed_password = get_password_hash(new_password)
            user.updated_at = datetime.now(timezone.utc)
            # Whoever knew the old password is signed out everywhere, and the
            # account's other reset links stop working.
            await sessions.end_all(db, user.id)
            await db.execute(
                update(PasswordResetToken)
                .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used.is_(False))
                .values(used=True)
            )
            await db.commit()

            logger.info(f"Password reset successful for user {user.id}")
            return True, None

        except Exception as e:
            await db.rollback()
            logger.error(f"Password reset failed: {type(e).__name__}")
            return False, "Password reset failed. Please try again."

    async def send_verification_email(
        self,
        user_id: UUID,
        email: str,
        username: str,
        ip_address: Optional[str],
        db: AsyncSession
    ) -> Tuple[bool, Optional[str]]:
        """
        Send email verification link to user.

        Args:
            user_id: User ID
            email: User's email address
            username: User's username
            ip_address: IP address of requester
            db: Database session

        Returns:
            Tuple of (success, error_message)
        """
        try:
            # Generate verification token
            verification_token = new_token()
            
            from app.services.email.email_service import VERIFICATION_LINK_HOURS

            expires_at = datetime.now(timezone.utc) + timedelta(hours=VERIFICATION_LINK_HOURS)

            # Store token in database
            token_entry = EmailVerificationToken(
                user_id=user_id,
                token_hash=hash_token(verification_token),
                expires_at=expires_at,
                ip_address=ip_address
            )

            db.add(token_entry)
            await db.commit()

            # Send verification email
            email_sent = email_service.send_verification_email(
                to_email=email,
                verification_token=verification_token,
                username=username
            )

            if not email_sent:
                logger.error("Failed to send a verification email")
                return False, "Failed to send verification email. Please try again."

            logger.info("Verification email sent")
            return True, None

        except Exception as e:
            await db.rollback()
            logger.error(f"Send verification email failed: {type(e).__name__}")
            return False, "Failed to send verification email"

    async def verify_email(
        self,
        token: str,
        db: AsyncSession
    ) -> Tuple[bool, Optional[str]]:
        """
        Verify user's email using verification token.

        Args:
            token: Verification token
            db: Database session

        Returns:
            Tuple of (success, error_message)
        """
        # Get verification token from database
        result = await db.execute(
            select(EmailVerificationToken).where(
                EmailVerificationToken.token_hash == hash_token(token),
                EmailVerificationToken.used == False
            ).with_for_update()
        )
        verification_token = result.scalar_one_or_none()

        if not verification_token:
            return False, "Invalid or expired verification token"

        # Check if token is expired
        if verification_token.expires_at < datetime.now(timezone.utc):
            return False, "Verification link has expired. Please request a new one."

        try:
            # Get user
            result = await db.execute(
                select(User).where(User.id == verification_token.user_id)
            )
            user = result.scalar_one_or_none()

            if not user:
                return False, "User not found"

            # Check if already verified
            if user.is_verified:
                return False, "Email already verified"

            # Mark user as verified
            user.is_verified = True
            user.updated_at = datetime.now(timezone.utc)

            # Mark token as used
            verification_token.used = True

            await db.commit()

            logger.info(f"Email verified for user {user.id}")
            return True, None

        except Exception as e:
            await db.rollback()
            logger.error(f"Email verification failed: {str(e)}")
            return False, "Email verification failed. Please try again."

    async def resend_verification_email(
        self,
        user_id: UUID,
        ip_address: Optional[str],
        db: AsyncSession
    ) -> Tuple[bool, Optional[str]]:
        """
        Resend verification email to user.

        Args:
            user_id: User ID
            ip_address: IP address of requester
            db: Database session

        Returns:
            Tuple of (success, error_message)
        """
        # Get user
        result = await db.execute(
            select(User).where(User.id == user_id)
        )
        user = result.scalar_one_or_none()

        if not user:
            return False, "User not found"

        if user.is_verified:
            return False, "Email already verified"

        # Check if a recent token was sent (rate limiting)
        result = await db.execute(
            select(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.used == False,
                EmailVerificationToken.created_at > datetime.now(timezone.utc) - timedelta(minutes=5)
            )
        )
        recent_token = result.scalar_one_or_none()

        if recent_token:
            return False, "Verification email was recently sent. Please wait 5 minutes before requesting again."

        # Send new verification email
        return await self.send_verification_email(
            user_id=user.id,
            email=user.email,
            username=user.username,
            ip_address=ip_address,
            db=db
        )

# Global instance
auth_service = AuthService()

__all__ = ['AuthService', 'auth_service']