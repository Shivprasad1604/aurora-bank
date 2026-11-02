"""Payment-specific domain errors with stable codes (mapped to RFC 9457 centrally)."""

from __future__ import annotations

from pbip_common.errors import Conflict, DomainError, Forbidden, RateLimited


class Unprocessable(DomainError):
    status = 422


class PayeeDuplicate(Conflict):
    code = "PAYEE_DUPLICATE"
    title = "This payee already exists."


class PayeeLimitReached(Unprocessable):
    code = "PAYEE_LIMIT_REACHED"
    title = "You have reached the maximum of 100 payees."


class NoMatchAcknowledgementRequired(Unprocessable):
    code = "NO_MATCH_ACK_REQUIRED"
    title = "The account holder name does not match. Please confirm you trust this payee."


class CloseMatchConfirmationRequired(Unprocessable):
    code = "CLOSE_MATCH_CONFIRMATION_REQUIRED"
    title = "The name is a close match. Please confirm the account holder's name."


class AccountNotFoundAtBank(Unprocessable):
    code = "PAYEE_ACCOUNT_NOT_FOUND"
    title = "We could not find this account at the receiving bank."


class PayeeNotUsable(Unprocessable):
    code = "PAYEE_NOT_USABLE"
    title = "This payee cannot receive payments."


class PayeeCoolingLimit(Unprocessable):
    code = "PAYEE_COOLING_LIMIT"
    title = "New payees can receive at most ₹50,000 in their first 24 hours."


class AccountFrozen(Forbidden):
    code = "ACCOUNT_FROZEN"
    title = "Outgoing payments are frozen on this account. Please contact Aurora Bank."


class LimitExceeded(Unprocessable):
    code = "LIMIT_EXCEEDED"
    title = "This payment exceeds your limits."


class AmountTooSmall(Unprocessable):
    code = "AMOUNT_TOO_SMALL"
    title = "The minimum transfer amount is ₹1."


class SameAccount(Unprocessable):
    code = "SAME_ACCOUNT"
    title = "Source and destination accounts must be different."


class OtpInvalid(Unprocessable):
    code = "OTP_INVALID"
    title = "The code you entered is incorrect."


class OtpExpired(Unprocessable):
    code = "OTP_EXPIRED"
    title = "The code has expired. Please request a new one."


class OtpAttemptsExceeded(Unprocessable):
    code = "OTP_ATTEMPTS_EXCEEDED"
    title = "Too many incorrect codes. The request has been cancelled."


class OtpResendNotAllowed(RateLimited):
    code = "OTP_RESEND_NOT_ALLOWED"
    title = "Please wait before requesting another code."


class NameCheckLimit(RateLimited):
    code = "NAME_CHECK_LIMIT"
    title = "Too many name checks. Please try again later."


class TransferNotActionable(Conflict):
    code = "TRANSFER_NOT_ACTIONABLE"
    title = "This transfer cannot be changed in its current state."
