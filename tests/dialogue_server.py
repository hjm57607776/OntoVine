"""No network calls. Exercise the desktop inbox with a deterministic response."""
from unittest.mock import patch
from tests.test_research import FIX,response
with patch("team_memory.dialogue.flash",return_value=response(FIX)):
    import tests.isolated_server
