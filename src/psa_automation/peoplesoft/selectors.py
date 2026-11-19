"""Central PeopleSoft selectors. Attribute selectors preserve literal `$` and `#` IDs."""

LOGIN_USERNAME = "#userid"
LOGIN_PASSWORD = "#pwd"
LOGIN_SUBMIT = 'button[name="submit"]'

MENU_GLOBAL_PAYROLL = '[id="fldra_HC_GLOBAL_PAYROLL"]'
MENU_PAYEE_DATA = '[id="fldra_HC_GP_PAYEE_DATA"]'
MENU_SOCIAL_SECURITY = '[id="fldra_HC_GPCE_SOC_SEC"]'
MENU_GLOBAL_PAYROLL_OPTIONS = (
    MENU_GLOBAL_PAYROLL,
    'a[href*="pt_fname=HC_GLOBAL_PAYROLL"]',
    'a[href*="FolderPath=PORTAL_ROOT_OBJECT.HC_GLOBAL_PAYROLL"][href*="IsFolder=true"]',
    'a:text-is("Global Payroll & Absence Mgmt")',
)
MENU_PAYEE_DATA_OPTIONS = (
    MENU_PAYEE_DATA,
    'a[href*="pt_fname=HC_GP_PAYEE_DATA"]',
    'a[href*="FolderPath=PORTAL_ROOT_OBJECT.HC_GLOBAL_PAYROLL.HC_GP_PAYEE_DATA"]',
    'a:text-is("Payee Data")',
)
MENU_SOCIAL_SECURITY_OPTIONS = (
    MENU_SOCIAL_SECURITY,
    'a[href*="pt_fname=HC_GPCE_SOC_SEC"]',
    'a[href*="FolderPath=PORTAL_ROOT_OBJECT.HC_GLOBAL_PAYROLL.HC_GP_PAYEE_DATA.HC_GPCE_SOC_SEC"]',
    'a:text-is("Social Security/Insurance")',
)
MENU_BPJS_COMPONENT = 'a[href*="SAG_BPJS_ADM"]'
MENU_BPJS_ACCESSIBLE_NAME = "BPJS Kesehatan on Behalf Admin"
MENU_DATA_IDN_COMPONENT = 'a[href*="SAG_BPJS_PYE"]'
MENU_DATA_IDN_ACCESSIBLE_NAME = "Maintain BPJS Data IDN"
MENU_BPJS_COMPONENT_OPTIONS = (
    MENU_BPJS_COMPONENT,
    'a:text-is("BPJS Kesehatan on Behalf Admin")',
)
MENU_DATA_IDN_COMPONENT_OPTIONS = (
    MENU_DATA_IDN_COMPONENT,
    'a:text-is("Maintain BPJS Data IDN")',
)

EMPLOYEE_ID = '[id="EMPLMT_SRCH_GBL_EMPLID"]'
DATA_IDN_EMPLOYEE_ID = '[id="SAG_BPJS_SRCH_EMPLID"]'
CORRECT_HISTORY = '[id="#ICCorrection"]'
RETURN_TO_SEARCH = '[id="#ICList"]'

FIELD_SELECTORS = {
    "no_kk": '[id="SAG_BPJS_SAG_NO_KK_BPJS$0"]',
    "no_ktp": '[id="SAG_BPJS_SAG_NO_KTP$0"]',
    "nama": '[id="SAG_BPJS_FULL_NAME$0"]',
    "status_peserta": '[id="SAG_BPJS_SAG_KODE_HUBKEL$0"]',
}
SAVE_BUTTON = '[id="#ICSave"]'
SAVE_CONFIRM_OK = '[id="#ICOK"]'

DATA_IDN_FIELD_SELECTORS = {
    "hubungan_keluarga": '[id="SAG_BPJS_EE_SAG_KODE_HUBKEL$0"]',
    "nomor_registrasi_bpjs": '[id="SAG_BPJS_EE_SAG_BPJS_EE_ID$0"]',
    "status_data_idn": '[id="SAG_BPJS_PYE_EFF_STATUS$0"]',
    "effective_date": '[id="SAG_BPJS_PYE_EFFDT$0"]',
    "kelas_rawat": '[id="SAG_BPJS_PYE_SAG_KLS_RWT$0"]',
    "bpjs_number": '[id="SAG_BPJS_PYE_SAG_BPJS_ER_ID$0"]',
}

BUSY_SELECTORS = (
    "#WAIT_win0",
    '[id="SAVED_win0"]',
    '[aria-label="Processing"]',
)

