"""Windows permissions for application-owned files."""
import os
import stat
from pathlib import Path


def restrict(path: Path):
    if os.name != "nt":
        return
    import win32api
    import win32security as sec
    info = path.lstat()
    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or (not path.is_dir() and info.st_nlink != 1):
        raise OSError("Refusing to change permissions on a linked path")
    token = sec.OpenProcessToken(win32api.GetCurrentProcess(), 8)
    user = sec.GetTokenInformation(token, sec.TokenUser)[0]
    acl = sec.ACL()
    for sid in (user, sec.ConvertStringSidToSid("S-1-5-18"), sec.ConvertStringSidToSid("S-1-5-32-544")):
        acl.AddAccessAllowedAceEx(sec.ACL_REVISION, 3 if path.is_dir() else 0, 0x1f01ff, sid)
    flags = sec.DACL_SECURITY_INFORMATION | sec.PROTECTED_DACL_SECURITY_INFORMATION
    current = sec.GetNamedSecurityInfo(str(path), sec.SE_FILE_OBJECT, sec.DACL_SECURITY_INFORMATION)
    old = current.GetSecurityDescriptorDacl()
    if old and current.GetSecurityDescriptorControl()[0] & 0x1000 and old.GetAceCount() == 3:
        if all(old.GetAce(i) == acl.GetAce(i) for i in range(3)):
            return
    sec.SetNamedSecurityInfo(str(path), sec.SE_FILE_OBJECT, flags, None, None, acl, None)


def cli_env():
    allowed = set(("PATH PATHEXT SYSTEMROOT WINDIR COMSPEC SYSTEMDRIVE TEMP TMP APPDATA LOCALAPPDATA "
                   "PROGRAMDATA PROGRAMFILES PROGRAMFILES(X86) PROGRAMW6432 USERPROFILE HOME HOMEDRIVE "
                   "HOMEPATH USERNAME USERDOMAIN COMPUTERNAME PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS "
                   "LANG LC_ALL TERM HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY SSL_CERT_FILE "
                   "REQUESTS_CA_BUNDLE NODE_EXTRA_CA_CERTS").split())
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}
