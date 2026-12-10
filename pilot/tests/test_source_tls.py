from contextlib import ExitStack
import ssl
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.parse import urlsplit
import warnings

from pilot import discovery_primary, proposal_inbox


class SourceTLS(TestCase):
    def check_transport(self, module, function, initial):
        context=ssl.create_default_context()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            context.minimum_version=initial
        url='https://iron-star.com/event/ironlady-test-2027'
        body=b'<html>bounded source</html>'
        response=Mock(status=200)
        headers={'Content-Type':'text/html','Content-Length':str(len(body))}
        response.getheader.side_effect=lambda name,default='': headers.get(name,default)
        response.getheaders.return_value=list(headers.items())
        response.read.return_value=body
        connection=Mock()
        connection.getresponse.return_value=response
        raw_socket,wrapped_socket=Mock(),Mock()
        with ExitStack() as stack:
            stack.enter_context(patch.object(module,'public_target',return_value=(urlsplit(url),'203.0.113.7')))
            stack.enter_context(patch.object(module.http.client,'HTTPSConnection',return_value=connection))
            stack.enter_context(patch.object(module.ssl,'create_default_context',return_value=context))
            connect=stack.enter_context(patch.object(module.socket,'create_connection',return_value=raw_socket))
            wrap=stack.enter_context(patch.object(context,'wrap_socket',return_value=wrapped_socket))
            result=function(url)
        self.assertGreaterEqual(context.minimum_version,ssl.TLSVersion.TLSv1_2)
        self.assertEqual(context.verify_mode,ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        connect.assert_called_once_with(('203.0.113.7',443),timeout=15)
        wrap.assert_called_once_with(raw_socket,server_hostname='iron-star.com')
        connection.close.assert_called_once()
        self.assertEqual(connection.sock,wrapped_socket)
        self.assertEqual(result if module is discovery_primary else result[2],body)
        return context

    def test_both_pinned_transports_upgrade_weak_minimum_and_keep_certificate_checks(self):
        for module,function in ((proposal_inbox,proposal_inbox.request_page),(discovery_primary,discovery_primary.request)):
            with self.subTest(module=module.__name__):
                self.check_transport(module,function,ssl.TLSVersion.TLSv1)

    def test_stricter_tls_policy_is_not_downgraded(self):
        for module,function in ((proposal_inbox,proposal_inbox.request_page),(discovery_primary,discovery_primary.request)):
            with self.subTest(module=module.__name__):
                context=self.check_transport(module,function,ssl.TLSVersion.TLSv1_3)
                self.assertEqual(context.minimum_version,ssl.TLSVersion.TLSv1_3)
