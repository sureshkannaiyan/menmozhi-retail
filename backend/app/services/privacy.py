"""Privacy consent validation for customer sign-up."""

def validate_registration_photo_consents(processing, storage) -> tuple[bool, bool]:
    if not isinstance(processing, bool) or not isinstance(storage, bool):
        raise ValueError("Please make an explicit selection for both photo consent options")
    if processing is not True or storage is not True:
        raise ValueError("Both Virtual Try-On photo-processing and retailer photo-storage permissions are required to create an account")
    return processing, storage
