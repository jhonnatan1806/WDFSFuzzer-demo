import pytest

from wdfs.naming import id_prefix, normalize, type_key


@pytest.mark.parametrize(
    "a, b",
    [
        ("clientes", "cliente"),
        ("cuentas", "cuenta"),
        ("transacciones", "transaccion"),
        ("Categorias", "categoria"),
        ("categories", "category"),
        ("users", "user"),
        ("stores", "store"),
    ],
)
def test_plural_y_singular_comparten_clave(a, b):
    assert type_key(a) == type_key(b)


def test_ss_no_se_recorta():
    assert type_key("address") == "address"


def test_normalize_quita_separadores():
    assert normalize("cuenta_id") == normalize("cuenta-id") == normalize("cuentaId") == "cuentaid"


def test_id_prefix():
    assert id_prefix("id") == ""
    assert id_prefix("cuentaId") == type_key("cuentas")
    assert id_prefix("transaccion_id") == type_key("transacciones")
    assert id_prefix("nombre") is None
