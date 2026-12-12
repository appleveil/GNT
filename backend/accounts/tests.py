from decimal import Decimal

from rest_framework import status

from lpc_backend.testing import APITestCase

from .models import AccountCode, FloorManager, Player, PlayerBankAccount, StaffUser


class AuthTests(APITestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='pass123', role=StaffUser.Role.OWNER)

    def test_login_returns_role_claim(self):
        response = self.client.post('/api/auth/login/', {'username': 'owner', 'password': 'pass123'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)

    def test_wrong_password_rejected(self):
        response = self.client.post('/api/auth/login/', {'username': 'owner', 'password': 'wrong'})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_login_is_case_insensitive(self):
        for attempt in ('OWNER', 'Owner', 'oWnEr'):
            response = self.client.post('/api/auth/login/', {'username': attempt, 'password': 'pass123'})
            self.assertEqual(response.status_code, status.HTTP_200_OK, attempt)

    def test_case_variant_username_rejected_on_create(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/staff-users/', {'username': 'Owner', 'password': 'x', 'role': StaffUser.Role.CASHIER},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class PlayerAPITests(APITestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.accountant = StaffUser.objects.create_user(
            username='accountant', password='x', role=StaffUser.Role.ACCOUNTANT,
        )

    def test_cashier_can_create_player(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/players/', {'account_code': 'WWI 1', 'display_name': 'Test Player'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_accountant_cannot_create_player(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.post('/api/players/', {'account_code': 'WWI 2', 'display_name': 'Test Player 2'})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_accountant_can_list_players(self):
        Player.objects.create(account_code='WWI 3', display_name='Existing')
        self.client.force_authenticate(self.accountant)
        response = self.client.get('/api/players/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)

    def test_anonymous_request_rejected(self):
        response = self.client.get('/api/players/')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_create_without_account_code_auto_assigns_from_the_pool(self):
        """
        AddPlayerModal.vue's "+ New Player" button (2026-10-02) — registers
        a brand-new player with no game-day/seat involved at all, mirroring
        seat_player's own player_fields path. See PlayerViewSet.create.
        """
        AccountCode.objects.create(code='WWI 900', account_number='9000000900', account_name='WWI 900 DVA')
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/players/', {'display_name': 'No Code Typed'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['account_code'], 'WWI 900')
        self.assertFalse(Player.objects.get(account_code='WWI 900').transactions.exists())

    def test_create_without_account_code_fails_when_pool_is_empty(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/players/', {'display_name': 'No Code Left'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('No available account codes', response.data['detail'])


class StaffAndFloorManagerAPITests(APITestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)

    def test_owner_can_create_staff_user(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/staff-users/',
            {'username': 'newcashier', 'password': '4821', 'role': StaffUser.Role.CASHIER},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_cashier_cannot_create_staff_user(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post(
            '/api/staff-users/',
            {'username': 'x', 'password': 'temp-pass-1', 'role': StaffUser.Role.CASHIER},
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_can_create_floor_manager(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/floor-managers/', {'name': 'Floor Boss', 'pin': '4321'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        fm = FloorManager.objects.get(pk=response.data['id'])
        self.assertTrue(fm.check_pin('4321'))
        self.assertNotIn('pin', response.data)  # write-only, never echoed back

    def test_cashier_cannot_create_floor_manager(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/floor-managers/', {'name': 'Floor Boss', 'pin': '4321'})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cashier_can_list_floor_managers(self):
        """Needed for the Open Game-Day 'who's authorizing' picker — relaxed 2026-09-14."""
        fm = FloorManager(name='Femi Floor', created_by=self.owner)
        fm.set_pin('1234')
        fm.save()
        inactive = FloorManager(name='Retired FM', created_by=self.owner, is_active=False)
        inactive.set_pin('1234')
        inactive.save()

        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/floor-managers/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        names = [row['name'] for row in response.data]
        self.assertIn('Femi Floor', names)
        self.assertNotIn('Retired FM', names)  # inactive hidden from non-Owner

    def test_owner_sees_inactive_floor_managers_too(self):
        inactive = FloorManager(name='Retired FM', created_by=self.owner, is_active=False)
        inactive.set_pin('1234')
        inactive.save()
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/floor-managers/')
        self.assertIn('Retired FM', [row['name'] for row in response.data])

    def test_cashier_can_list_owners_only(self):
        """Added 2026-09-14: the Open Game-Day picker needs Owner names, not the full staff list."""
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/staff-users/owners/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(all(row['role'] == StaffUser.Role.OWNER for row in response.data))
        self.assertIn('owner', [row['username'] for row in response.data])
        self.assertNotIn('cashier', [row['username'] for row in response.data])

    def test_cashier_cannot_list_all_staff_users(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/staff-users/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_can_reset_a_staff_users_password(self):
        """Phase C gap: StaffUserSerializer (used for update) has no password
        field at all — this dedicated action is the only way to change an
        existing user's password. Confirms the new password actually
        authenticates, not just that the call succeeds."""
        self.client.force_authenticate(self.owner)
        response = self.client.post(f'/api/staff-users/{self.cashier.id}/reset-password/', {'password': '739154'})
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.cashier.refresh_from_db()
        self.assertTrue(self.cashier.check_password('739154'))

    def test_cashier_cannot_reset_a_staff_users_password(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post(f'/api/staff-users/{self.owner.id}/reset-password/', {'password': 'new-pass-123'})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_reset_password_rejects_a_short_password(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(f'/api/staff-users/{self.cashier.id}/reset-password/', {'password': 'short'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class FloorManagerRoleAndStaffMemberTests(APITestCase):
    """
    Floor Manager as a real logged-in role, added 2026-09-17 alongside the
    named-staff roster it's meant to manage (named "Service Staff", then
    "Masseuse", then generalized to StaffMember on 2026-09-23 to also cover
    Dealer/Service — see StaffMember's own docstring and PLAN.md's entries).
    The existing PIN-witness FloorManager model/mechanic is unaffected;
    this covers only the login + StaffMember-roster pieces.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner2', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier2', password='x', role=StaffUser.Role.CASHIER)
        self.fm_login = StaffUser.objects.create_user(
            username='fm1', password='x', role=StaffUser.Role.FLOOR_MANAGER,
        )

    def test_floor_manager_can_log_in(self):
        response = self.client.post('/api/auth/login/', {'username': 'fm1', 'password': 'x'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)

    def test_floor_manager_pin_witness_record_can_link_to_the_login(self):
        """The two credentials — PIN-witness and login — are separate but
        linkable for the same real person; linking doesn't change how the
        PIN-witness mechanic itself works (_resolve_floor_manager)."""
        fm = FloorManager(name='Femi Floor', created_by=self.owner, staff_user=self.fm_login)
        fm.set_pin('1234')
        fm.save()
        self.assertEqual(fm.staff_user, self.fm_login)
        self.assertTrue(fm.check_pin('1234'))  # unaffected by the link

    def test_floor_manager_can_create_a_staff_member(self):
        self.client.force_authenticate(self.fm_login)
        response = self.client.post('/api/staff-members/', {'name': 'Tunde', 'role': 'MASSEUSE'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_owner_can_also_create_a_staff_member(self):
        """Added 2026-09-23 — Masseuse/Dealer/Service are addable from the
        Admin page's own section, none of them a real login (see
        StaffUser.Role's own comment for why that was reverted)."""
        self.client.force_authenticate(self.owner)
        for role in ('MASSEUSE', 'DEALER', 'SERVICE'):
            response = self.client.post('/api/staff-members/', {'name': f'Person {role}', 'role': role})
            self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
            self.assertEqual(response.data['role'], role)

    def test_cashier_cannot_create_a_staff_member(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/staff-members/', {'name': 'Blessing', 'role': 'MASSEUSE'})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_any_staff_can_list_staff_members(self):
        """Needed for the Tip entry form's Masseuse picker."""
        from .models import StaffMember
        StaffMember.objects.create(name='Blessing', role='MASSEUSE', created_by=self.owner)
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/staff-members/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('Blessing', [row['name'] for row in response.data])

    def test_inactive_staff_member_hidden_from_non_floor_manager_non_owner(self):
        from .models import StaffMember
        StaffMember.objects.create(name='Retired Server', role='SERVICE', created_by=self.owner, is_active=False)
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/staff-members/')
        self.assertNotIn('Retired Server', [row['name'] for row in response.data])

    def test_role_query_param_filters_the_list(self):
        """Added 2026-09-23 — the Tip picker (and the Floor Manager's own
        "Masseuses" screen) only ever want role=MASSEUSE, not Dealer/Service
        too. Mirrors StaffUserViewSet.owners' own role-filtering pattern."""
        from .models import StaffMember
        StaffMember.objects.create(name='Blessing', role='MASSEUSE', created_by=self.owner)
        StaffMember.objects.create(name='Femi', role='DEALER', created_by=self.owner)
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/staff-members/?role=MASSEUSE')
        names = [row['name'] for row in response.data]
        self.assertIn('Blessing', names)
        self.assertNotIn('Femi', names)


class PlayerBankAccountAPITests(APITestCase):
    """
    Found live 2026-09-14: setting a new default bank account crashed with an
    IntegrityError (one_default_bank_account_per_player) because nothing
    unset the old default first — the constraint was correct, the view was
    the bug.
    """

    def setUp(self):
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI 1', display_name='Test Player')
        self.client.force_authenticate(self.cashier)

    def test_setting_a_new_default_unsets_the_old_one(self):
        first = PlayerBankAccount.objects.create(
            player=self.player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test Player', is_default=True,
        )
        second = PlayerBankAccount.objects.create(
            player=self.player, bank_name='Access Bank', bank_code='044', account_number='9998887776',
            account_name='Test Player', is_default=False,
        )
        response = self.client.patch(
            f'/api/players/{self.player.id}/bank-accounts/{second.id}/', {'is_default': True},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_default)
        self.assertTrue(second.is_default)

    def test_creating_a_new_default_unsets_the_old_one(self):
        PlayerBankAccount.objects.create(
            player=self.player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test Player', is_default=True,
        )
        response = self.client.post(f'/api/players/{self.player.id}/bank-accounts/', {
            'bank_name': 'Access Bank', 'bank_code': '044', 'account_number': '9998887776',
            'account_name': 'Test Player', 'is_default': True,
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            PlayerBankAccount.objects.filter(player=self.player, is_default=True).count(), 1,
        )


class AccountCodeAPITests(APITestCase):
    """The Account Code / DVA pool (Admin page, added 2026-09-25) — see AccountCode's own docstring."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='ac_owner', password='x', role=StaffUser.Role.OWNER)
        self.accountant = StaffUser.objects.create_user(
            username='ac_accountant', password='x', role=StaffUser.Role.ACCOUNTANT,
        )
        self.cashier = StaffUser.objects.create_user(username='ac_cashier', password='x', role=StaffUser.Role.CASHIER)

    def _row(self, code, number, name=None):
        return {'code': code, 'account_number': number, 'account_name': name or f'{code} DVA'}

    def test_owner_can_bulk_add_codes(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/account-codes/', {
            'codes': [self._row('WWI 100', '9000000100'), self._row('WWI 101', '9000000101'), self._row('WWI 100', '9000000100')],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(response.data['created']), 2)  # in-batch duplicate collapsed, not double-created
        self.assertEqual(len(response.data['errors']), 1)
        self.assertEqual(AccountCode.objects.filter(code__in=['WWI 100', 'WWI 101']).count(), 2)

    def test_incomplete_row_is_reported_not_fatal(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/account-codes/', {
            'codes': [{'code': 'WWI 99', 'account_number': '', 'account_name': 'Missing number'}, self._row('WWI 98', '9000000098')],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(response.data['created']), 1)
        self.assertEqual(len(response.data['errors']), 1)

    def test_adding_an_already_existing_code_or_number_is_reported_not_fatal(self):
        AccountCode.objects.create(code='WWI 102', account_number='9000000102', account_name='WWI 102 DVA')
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/account-codes/', {
            'codes': [
                self._row('WWI 102', '9000000200'),  # code collides
                self._row('WWI 200', '9000000102'),  # account_number collides
                self._row('WWI 103', '9000000103'),  # clean
            ],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(response.data['created']), 1)
        self.assertEqual(len(response.data['errors']), 2)

    def test_account_number_must_be_exactly_10_digits(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/account-codes/', {
            'codes': [
                self._row('WWI 110', '900000011'),  # 9 digits
                self._row('WWI 111', '90000001122'),  # 11 digits
                self._row('WWI 112', '900000011A'),  # non-digit
                self._row('WWI 113', '9000000113'),  # clean — still gets created
            ],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(response.data['created']), 1)
        self.assertEqual(len(response.data['errors']), 3)
        for err in response.data['errors']:
            self.assertIn('exactly 10 digits', err)
        self.assertEqual(AccountCode.objects.filter(code='WWI 113').count(), 1)
        self.assertFalse(AccountCode.objects.filter(code__in=['WWI 110', 'WWI 111', 'WWI 112']).exists())

    def test_single_row_create_also_enforces_10_digits(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/account-codes/', self._row('WWI 114', '12345'), format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('account_number', response.data)

    def test_accountant_can_manage_the_pool_cashier_cannot(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.post('/api/account-codes/', {'codes': [self._row('WWI 104', '9000000104')]}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/account-codes/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_available_count_is_open_to_every_role_but_excludes_linked(self):
        AccountCode.objects.create(code='WWI 105', account_number='9000000105', account_name='WWI 105 DVA')
        linked_player = Player.objects.create(account_code='WWI 106', display_name='Linked')
        AccountCode.objects.create(
            code='WWI 106', account_number='9000000106', account_name='WWI 106 DVA', linked_player=linked_player,
        )

        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/account-codes/available-count/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)


class ChangePasswordTests(APITestCase):
    """A logged-in user changing their OWN password (added 2026-12-12)."""

    def setUp(self):
        self.cashier = StaffUser.objects.create_user(username='cp_cashier', password='oldpass123', role=StaffUser.Role.CASHIER)
        self.client.force_authenticate(self.cashier)

    def test_changes_password_with_correct_current(self):
        response = self.client.post(
            '/api/auth/change-password/', {'current_password': 'oldpass123', 'new_password': '482193'},
        )
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.cashier.refresh_from_db()
        self.assertTrue(self.cashier.check_password('482193'))

    def test_wrong_current_password_rejected(self):
        response = self.client.post(
            '/api/auth/change-password/', {'current_password': 'nope', 'new_password': 'brandNew-4821'},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.cashier.refresh_from_db()
        self.assertTrue(self.cashier.check_password('oldpass123'))

    def test_weak_or_unchanged_password_rejected(self):
        for new in ('short', 'oldpass123'):
            response = self.client.post(
                '/api/auth/change-password/', {'current_password': 'oldpass123', 'new_password': new},
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, new)

    def test_requires_login(self):
        self.client.force_authenticate(None)
        response = self.client.post(
            '/api/auth/change-password/', {'current_password': 'oldpass123', 'new_password': 'brandNew-4821'},
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class UniquePlayerNameTests(APITestCase):
    """Player names are unique among active players; a retried create returns the same player (2026-12-12)."""

    def setUp(self):
        self.cashier = StaffUser.objects.create_user(username='un_cashier', password='x', role=StaffUser.Role.CASHIER)
        for i in range(4):
            AccountCode.objects.create(code=f'UN {i}', account_number=f'800000000{i}', account_name=f'UN {i}')
        self.client.force_authenticate(self.cashier)

    def test_duplicate_name_rejected_case_and_space_insensitive(self):
        first = self.client.post('/api/players/', {'display_name': 'Ada Obi'})
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        second = self.client.post('/api/players/', {'display_name': '  ada   OBI '})
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Player.objects.count(), 1)
        self.assertEqual(AccountCode.objects.filter(linked_player__isnull=True).count(), 3)  # no code wasted

    def test_retry_with_same_idempotency_key_returns_same_player(self):
        a = self.client.post('/api/players/', {'display_name': 'Ngozi'}, HTTP_IDEMPOTENCY_KEY='key-1')
        b = self.client.post('/api/players/', {'display_name': 'Ngozi'}, HTTP_IDEMPOTENCY_KEY='key-1')
        self.assertEqual(a.status_code, status.HTTP_201_CREATED)
        self.assertEqual(b.status_code, status.HTTP_201_CREATED)
        self.assertEqual(a.data['id'], b.data['id'])
        self.assertEqual(Player.objects.count(), 1)
        self.assertEqual(AccountCode.objects.filter(linked_player__isnull=True).count(), 3)

    def test_deactivated_player_does_not_block_the_name(self):
        Player.objects.create(account_code='OLD 1', display_name='Chidi', is_active=False)
        response = self.client.post('/api/players/', {'display_name': 'Chidi'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_rename_to_an_existing_name_rejected(self):
        Player.objects.create(account_code='R 1', display_name='Femi')
        other = Player.objects.create(account_code='R 2', display_name='Tunde')
        response = self.client.patch(f'/api/players/{other.id}/', {'display_name': 'femi'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class AccountCodeEditTests(APITestCase):
    """Editing an account code, locked once a payment exists for its player (added 2026-12-12)."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='ace_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='ace_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.free = AccountCode.objects.create(code='E 1', account_number='7000000001', account_name='E 1 DVA')
        self.player = Player.objects.create(account_code='E 2', display_name='Linked Eve')
        self.linked = AccountCode.objects.create(
            code='E 2', account_number='7000000002', account_name='E 2 DVA', linked_player=self.player,
        )
        self.client.force_authenticate(self.owner)

    def test_unlinked_code_can_be_edited(self):
        response = self.client.patch(f'/api/account-codes/{self.free.id}/', {'code': 'E 1B', 'account_name': 'New'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.free.refresh_from_db()
        self.assertEqual((self.free.code, self.free.account_name), ('E 1B', 'New'))

    def test_editing_a_linked_code_updates_the_players_copy(self):
        response = self.client.patch(f'/api/account-codes/{self.linked.id}/', {'code': 'E 2B'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.player.refresh_from_db()
        self.assertEqual(self.player.account_code, 'E 2B')

    def test_code_with_a_recorded_payment_is_locked(self):
        from gaming.models import Transaction

        Transaction.objects.create(
            player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000),
            channel=Transaction.Channel.TRANSFER_DVA, recorded_by=None,
        )
        listing = self.client.get('/api/account-codes/')
        row = next(r for r in listing.data if r['id'] == self.linked.id)
        self.assertTrue(row['is_locked'])
        response = self.client.patch(f'/api/account-codes/{self.linked.id}/', {'account_name': 'Changed'})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.linked.refresh_from_db()
        self.assertEqual(self.linked.account_name, 'E 2 DVA')

    def test_cashier_cannot_edit(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.patch(f'/api/account-codes/{self.free.id}/', {'account_name': 'Nope'})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class CashierPinTests(APITestCase):
    """Cashier login is a 4-6 digit PIN, with lockout (added 2026-12-12)."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='pin_owner', password='ownerpass-91', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(
            username='pin_cashier', password='1234', role=StaffUser.Role.CASHIER, must_set_pin=True,
        )

    def test_create_cashier_rejects_non_digit_or_wrong_length(self):
        self.client.force_authenticate(self.owner)
        for bad in ['123', '1234567', 'abcd12', 'longpassword1']:
            response = self.client.post(
                '/api/staff-users/', {'username': f'c{len(bad)}x', 'password': bad, 'role': StaffUser.Role.CASHIER},
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, bad)

    def test_other_roles_still_need_a_real_password(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/staff-users/', {'username': 'acct1', 'password': '1234', 'role': StaffUser.Role.ACCOUNTANT},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_login_reports_must_set_pin_and_change_clears_it(self):
        response = self.client.post('/api/auth/login/', {'username': 'pin_cashier', 'password': '1234'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['must_set_pin'])
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/auth/change-password/', {'current_password': '1234', 'new_password': '5821'})
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.client.force_authenticate(None)
        self.assertEqual(
            self.client.post('/api/auth/login/', {'username': 'pin_cashier', 'password': '1234'}).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        response = self.client.post('/api/auth/login/', {'username': 'pin_cashier', 'password': '5821'})
        self.assertFalse(response.data['must_set_pin'])

    def test_cashier_cannot_change_to_a_long_password(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post(
            '/api/auth/change-password/', {'current_password': '1234', 'new_password': 'a-long-password-1'},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_locks_after_five_failures_and_owner_unlocks(self):
        for _ in range(5):
            self.client.post('/api/auth/login/', {'username': 'pin_cashier', 'password': '0000'})
        # Even the right PIN is refused while locked.
        response = self.client.post('/api/auth/login/', {'username': 'pin_cashier', 'password': '1234'})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.client.force_authenticate(self.owner)
        listing = self.client.get('/api/staff-users/')
        rows = listing.data['results'] if isinstance(listing.data, dict) else listing.data
        self.assertTrue(next(r for r in rows if r['username'] == 'pin_cashier')['is_locked'])
        self.assertEqual(self.client.post(f'/api/staff-users/{self.cashier.id}/unlock/').status_code, 204)
        self.client.force_authenticate(None)
        response = self.client.post('/api/auth/login/', {'username': 'pin_cashier', 'password': '1234'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)


class MultipleAccountCodesTests(APITestCase):
    """A player can hold several account codes (added 2026-12-12)."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='mac_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='mac_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='M 1', display_name='Multi Mia')
        self.primary = AccountCode.objects.create(
            code='M 1', account_number='8000000001', account_name='M 1', linked_player=self.player,
        )
        self.spare = AccountCode.objects.create(code='M 2', account_number='8000000002', account_name='M 2')
        self.spare2 = AccountCode.objects.create(code='M 3', account_number='8000000003', account_name='M 3')
        self.client.force_authenticate(self.owner)

    def test_links_next_free_code_and_lists_all_codes(self):
        response = self.client.post(f'/api/players/{self.player.id}/link-account-code/')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data['account_codes'], ['M 1', 'M 2'])
        self.assertEqual(response.data['account_code'], 'M 1')  # primary unchanged
        self.spare.refresh_from_db()
        self.assertEqual(self.spare.linked_player_id, self.player.id)

    def test_links_a_chosen_code_and_rejects_one_already_taken(self):
        ok = self.client.post(f'/api/players/{self.player.id}/link-account-code/', {'account_code_id': self.spare2.id})
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        again = self.client.post(f'/api/players/{self.player.id}/link-account-code/', {'account_code_id': self.spare2.id})
        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)

    def test_empty_pool_is_a_clear_error(self):
        AccountCode.objects.filter(linked_player__isnull=True).delete()
        response = self.client.post(f'/api/players/{self.player.id}/link-account-code/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cashier_cannot_link(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post(f'/api/players/{self.player.id}/link-account-code/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_editing_a_secondary_code_leaves_the_primary_alone(self):
        self.client.post(f'/api/players/{self.player.id}/link-account-code/')
        response = self.client.patch(f'/api/account-codes/{self.spare.id}/', {'code': 'M 2B'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.player.refresh_from_db()
        self.assertEqual(self.player.account_code, 'M 1')

    def test_payment_on_one_code_locks_only_that_code(self):
        from gaming.models import Transaction

        self.client.post(f'/api/players/{self.player.id}/link-account-code/')
        Transaction.objects.create(
            player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000),
            channel=Transaction.Channel.TRANSFER_DVA, recorded_by=None, account_code=self.primary,
        )
        listing = {r['id']: r for r in self.client.get('/api/account-codes/').data}
        self.assertTrue(listing[self.primary.id]['is_locked'])
        self.assertFalse(listing[self.spare.id]['is_locked'])

    def test_older_payment_without_a_code_locks_every_code_of_the_player(self):
        from gaming.models import Transaction

        self.client.post(f'/api/players/{self.player.id}/link-account-code/')
        Transaction.objects.create(
            player=self.player, type=Transaction.Type.PAYMENT_CASH, amount=Decimal(500),
            channel=Transaction.Channel.CASHIER, recorded_by=self.owner,
        )
        listing = {r['id']: r for r in self.client.get('/api/account-codes/').data}
        self.assertTrue(listing[self.primary.id]['is_locked'])
        self.assertTrue(listing[self.spare.id]['is_locked'])
