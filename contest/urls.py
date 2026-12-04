from django.urls import path
from . import room_views, office_views, views, news_views, aihint_views
from . import exam_views, exam_report, scratch_views
from . import exam_guard
from . import moderation_views
from . import activity
from . import dashboard
from . import codegame_views
from . import island_views
from . import duel_views

urlpatterns = [
    path('manifest.webmanifest', views.web_manifest, name='manifest'),
    path('favicon.ico', views.favicon),
    # Дуэли
    path('duels/', duel_views.duels_home, name='duels'),
    path('duels/find/', duel_views.duels_find, name='duels_find'),
    path('duels/leave/', duel_views.duels_leave, name='duels_leave'),
    path('duels/status/', duel_views.duels_status, name='duels_status'),
    path('duels/toggle/', duel_views.duels_toggle, name='duels_toggle'),
    path('duels/class/', duel_views.duels_class_toggle, name='duels_class_toggle'),
    path('duels/class-tags/', duel_views.duels_class_tags, name='duels_class_tags'),
    path('duels/group-tags/', duel_views.duels_group_tags, name='duels_group_tags'),
    path('duels/<int:duel_id>/', duel_views.duel_match, name='duel_match'),
    path('duels/<int:duel_id>/state/', duel_views.duel_state, name='duel_state'),
    path('duels/<int:duel_id>/leave/', duel_views.duel_leave, name='duel_leave'),
    path('duels/<int:duel_id>/resign/', duel_views.duel_resign, name='duel_resign'),
    path('duels/<int:duel_id>/giveup/', duel_views.duel_giveup, name='duel_giveup'),
    path('duels/<int:duel_id>/task/<int:duel_task_id>/submit/', duel_views.duel_submit, name='duel_submit'),

    # Главная страница - каталог задач
    path('', views.all_tasks_view, name='all_tasks'),

    # Детальная страница задачи и отправка кода
    path('task/<int:task_id>/', views.task_detail, name='task_detail'),
    path('task/<int:task_id>/draft/', views.task_draft, name='task_draft'),


    # Рейтинг и профиль
    path('leaderboard/', views.leaderboard, name='leaderboard'),
    path('scratch/', scratch_views.scratch_home, name='scratch_home'),
    path('scratch/<str:key>/', scratch_views.scratch_level, name='scratch_level'),
    path('scratch/<str:key>/check/', scratch_views.scratch_check, name='scratch_check'),
    path('teacher/scratch/', scratch_views.scratch_teacher, name='scratch_teacher'),
    path('teacher/my-classes/', views.teacher_my_classes, name='teacher_my_classes'),
    path('hall-of-fame/', views.hall_of_fame, name='hall_of_fame'),
    path('hall-of-fame/reconcile/', views.hall_reconcile, name='hall_reconcile'),
    path('hall-of-fame/disqualify/', views.hall_disqualify, name='hall_disqualify'),
    path('notice/seen/', views.notice_seen, name='notice_seen'),
    path('leaderboard/class-bonus/', views.add_class_bonus, name='add_class_bonus'),
    path('leaderboard/exclude/<int:student_id>/', views.leaderboard_exclude, name='leaderboard_exclude'),
    path('profile/', views.profile_view, name='profile'),
    path('profile/avatar/', views.profile_avatar, name='profile_avatar'),
    path('profile/banner/', views.profile_banner, name='profile_banner'),
    path('profile/password/', views.profile_password, name='profile_password'),
    path('republic-day/', views.republic_day, name='republic_day'),
    path('challenge/<str:key>/', views.challenge, name='challenge'),
    path('challenge/<str:key>/pick/', views.challenge_pick, name='challenge_pick'),
    path('shop/', views.shop, name='shop'),
    path('shop/buy/', views.shop_buy, name='shop_buy'),
    path('shop/custom/', views.shop_custom, name='shop_custom'),
    path('shop/avatar/', views.avatar_upload, name='avatar_upload'),
    path('shop/item/<str:key>/<int:ver>.webp', views.shop_item_img, name='shop_item_img'),
    path('teacher/shop/', views.shop_admin, name='shop_admin'),
    path('avatar/<int:sid>/<int:ver>.webp', views.custom_avatar_img, name='custom_avatar_img'),

    # Курсы
    path('courses/', views.courses_view, name='courses'),
    path('gift/', views.daily_gift, name='daily_gift'),
    path('courses/<int:course_id>/', views.course_detail, name='course_detail'),
    path('courses/topics/<int:topic_id>/video/', views.topic_video, name='topic_video'),
    path('courses/topics/<int:topic_id>/theory/', views.topic_theory, name='topic_theory'),
    path('courses/subtopics/<int:subtopic_id>/theory/', views.subtopic_theory, name='subtopic_theory'),

    # Авторизация и регистрация
    path('register/', views.register, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),

    # Переключатель языка условий задач (RU/KZ)
    path('lang/<str:lang>/', views.set_content_lang, name='set_content_lang'),

    # СОР / СОЧ (БЖБ / ТЖБ)
    path('exams/', exam_views.exam_list, name='exam_list'),
    path('exams/new/', exam_views.exam_create, name='exam_create'),
    path('exams/<int:exam_id>/', exam_views.exam_detail, name='exam_detail'),
    path('exams/<int:exam_id>/start/', exam_views.exam_start, name='exam_start'),
    path('exams/<int:exam_id>/finish/', exam_views.exam_finish, name='exam_finish'),
    path('exams/<int:exam_id>/run/', exam_guard.exam_run, name='exam_run'),
    path('exams/<int:exam_id>/retake/<int:retake_id>/run/', exam_guard.exam_run, name='retake_run'),
    path('exams/attempt/<int:attempt_id>/arm/', exam_guard.exam_arm, name='exam_arm'),
    path('exams/attempt/<int:attempt_id>/exit/', exam_guard.exam_exit, name='exam_exit'),
    path('exams/attempt/<int:attempt_id>/lang/', exam_guard.exam_lang, name='exam_lang'),
    path('exams/attempt/<int:attempt_id>/scores/', exam_guard.exam_scores, name='exam_scores'),
    path('exams/attempt/<int:attempt_id>/restore/', exam_guard.exam_restore, name='exam_restore'),
    path('exams/<int:exam_id>/participants/', exam_views.olympiad_participants, name='olympiad_participants'),
    path('olympiads/', exam_views.olympiad_list, name='olympiad_list'),
    path('exams/<int:exam_id>/preview/', exam_views.exam_preview, name='exam_preview'),
    path('exams/<int:exam_id>/preview/<int:task_id>/', exam_views.exam_preview, name='exam_preview_task'),
    path('run/cpp/', exam_views.run_cpp, name='run_cpp'),
    path('olympiads/<int:exam_id>/tasks/', exam_views.olympiad_tasks, name='olympiad_tasks'),
    path('olympiads/<int:exam_id>/upsolve/', exam_views.olympiad_upsolve, name='olympiad_upsolve'),
    path('olympiads/<int:exam_id>/upsolve/<int:task_id>/', exam_views.olympiad_upsolve_task, name='olympiad_upsolve_task'),
    path('olympiads/<int:exam_id>/upsolve/toggle/', exam_views.olympiad_upsolve_toggle, name='olympiad_upsolve_toggle'),
    path('exams/<int:exam_id>/task/<int:task_id>/', exam_views.exam_task, name='exam_task'),
    path('exams/<int:exam_id>/edit/', exam_views.exam_edit, name='exam_edit'),
    path('exams/<int:exam_id>/delete/', exam_views.exam_delete, name='exam_delete'),
    path('exams/<int:exam_id>/results/', exam_views.exam_results, name='exam_results'),
    # Пересдача СОР/СОЧ
    path('exams/<int:exam_id>/retake/new/', exam_views.retake_create, name='retake_create'),
    path('exams/<int:exam_id>/retake/<int:retake_id>/', exam_views.exam_detail, name='retake_detail'),
    path('exams/<int:exam_id>/retake/<int:retake_id>/start/', exam_views.exam_start, name='retake_start'),
    path('exams/<int:exam_id>/retake/<int:retake_id>/finish/', exam_views.exam_finish, name='retake_finish'),
    path('exams/<int:exam_id>/retake/<int:retake_id>/task/<int:task_id>/', exam_views.exam_task, name='retake_task'),
    path('exams/<int:exam_id>/retake/<int:retake_id>/results/', exam_views.exam_results, name='retake_results'),
    path('exams/<int:exam_id>/retake/<int:retake_id>/delete/', exam_views.retake_delete, name='retake_delete'),

    # Кабинет преподавателя
    path('analytics/', dashboard.admin_dashboard, name='admin_dashboard'),
    path('analytics/sor-soch/', exam_report.exam_report, name='exam_report'),
    path('teacher/', views.teacher_dashboard, name='teacher_dashboard'),
    path('teacher/errors/', views.error_preview, name='error_preview'),
    path('teacher/errors/<str:kind>/', views.error_preview, name='error_preview_kind'),
    path('teacher/grade/<int:submission_id>/', views.grade_submission, name='grade_submission'),

    # Управление курсами учителем (без Django admin)
    path('teacher/courses/create/', views.course_create, name='course_create'),
    path('teacher/courses/<int:course_id>/manage/', views.course_manage, name='course_manage'),
    path('teacher/courses/<int:course_id>/edit/', views.course_edit, name='course_edit'),
    path('teacher/courses/<int:course_id>/delete/', views.course_delete, name='course_delete'),
    path('teacher/topics/<int:topic_id>/delete/', views.topic_delete, name='topic_delete'),
    path('teacher/courses/<int:course_id>/analytics/', views.course_analytics, name='course_analytics'),
    path('teacher/courses/<int:course_id>/topics/add/', views.topic_create, name='topic_create'),
    path('teacher/topics/<int:topic_id>/edit/', views.topic_edit, name='topic_edit'),
    path('teacher/topics/<int:topic_id>/subtopics/add/', views.subtopic_create, name='subtopic_create'),
    path('teacher/subtopics/<int:subtopic_id>/edit/', views.subtopic_edit, name='subtopic_edit'),
    path('teacher/subtopics/<int:subtopic_id>/delete/', views.subtopic_delete, name='subtopic_delete'),

    # Задачи: любой учитель может редактировать любую задачу (условие, пример, тесты, теги)
    path('teacher/tasks/', views.task_tags_list, name='task_tags_list'),
    path('teacher/tasks/new/', views.task_create, name='task_create'),
    path('teacher/tasks/import/', views.task_import, name='task_import'),
    path('teacher/tasks/<int:task_id>/edit/', views.task_edit, name='task_edit'),
    path('teacher/tasks/<int:task_id>/tags/', views.task_tags_edit, name='task_tags_edit'),  # старый адрес

    # Управление учениками — доступно любому учителю для всех учеников
    path('teacher/students/', views.student_list, name='student_list'),
    path('teacher/edupage-names/', activity.edupage_names, name='edupage_names'),
    path('teacher/games/', codegame_views.games_hub, name='games_hub'),
    path('teacher/games/bomb/', codegame_views.games_manage, name='codegames_manage'),
    path('teacher/games/<int:game_id>/', codegame_views.game_edit, name='codegame_edit'),
    path('teacher/games/<int:game_id>/delete/', codegame_views.game_delete, name='codegame_delete'),
    path('teacher/games/island/', island_views.manage, name='island_manage'),
    path('teacher/games/island/<int:game_id>/', island_views.control, name='island_control'),
    path('teacher/games/island/<int:game_id>/state/', island_views.control_state, name='island_control_state'),
    path('teacher/games/island/<int:game_id>/action/', island_views.control_action, name='island_control_action'),
    path('games/island/<int:game_id>/', island_views.play, name='island_play'),
    path('games/island/<int:game_id>/state/', island_views.play_state, name='island_state'),
    path('games/island/<int:game_id>/lang/', island_views.play_lang, name='island_lang'),
    path('room/', room_views.room_enter, name='room_enter'),
    path('office/', office_views.office_play, name='office_play'),
    path('office/state/', office_views.office_state, name='office_state'),
    path('office/act/', office_views.office_act, name='office_act'),
    path('office/lang/', office_views.office_lang, name='office_lang'),
    path('office/bot/', office_views.office_bot, name='office_bot'),
    path('room/<int:room_id>/', room_views.room_play, name='room_play'),
    path('room/<int:room_id>/state/', room_views.room_state, name='room_state'),
    path('room/<int:room_id>/act/', room_views.room_act, name='room_act'),
    path('room/<int:room_id>/lang/', room_views.room_lang, name='room_lang'),
    path('room/<int:room_id>/theory/<str:kind>/<int:item_id>/', room_views.room_theory, name='room_theory'),
    path('teacher/room/', room_views.room_manage, name='room_manage'),
    path('teacher/room/<int:room_id>/close/', room_views.room_close, name='room_close'),
    path('games/island/<int:game_id>/arm/', island_views.play_arm, name='island_arm'),
    path('games/island/<int:game_id>/exit/', island_views.play_exit, name='island_exit'),
    path('games/island/<int:game_id>/move/', island_views.play_move, name='island_move'),
    path('games/island/<int:game_id>/answer/', island_views.play_answer, name='island_answer'),
    path('games/island/<int:game_id>/khan/', island_views.play_khan, name='island_khan'),
    path('games/', codegame_views.games, name='codegames'),
    path('games/<int:game_id>/start/', codegame_views.game_start, name='codegame_start'),
    path('games/run/<int:run_id>/', codegame_views.game_play, name='codegame_play'),
    path('games/run/<int:run_id>/answer/', codegame_views.game_answer, name='codegame_answer'),
    path('games/run/<int:run_id>/arm/', codegame_views.game_arm, name='codegame_arm'),
    path('games/run/<int:run_id>/forfeit/', codegame_views.game_forfeit, name='codegame_forfeit'),
    path('teacher/students/<int:student_id>/coins/', views.student_coins, name='student_coins'),
    path('teacher/coins/', views.coin_grant_search, name='coin_grant_search'),
    path('teacher/activity/', activity.student_activity, name='student_activity'),
    path('teacher/suspicious/', moderation_views.suspicious_students, name='suspicious_students'),
    path('teacher/students/<int:student_id>/block/', moderation_views.student_toggle_block, name='student_toggle_block'),
    path('teacher/students/create/', views.student_create, name='student_create'),
    path('teacher/students/<int:student_id>/edit/', views.student_edit, name='student_edit'),
    path('teacher/students/<int:student_id>/delete/', views.student_delete, name='student_delete'),
    path('teacher/students/<int:student_id>/avatar/remove/', views.student_avatar_remove, name='student_avatar_remove'),
    # новости
    path('news/', news_views.news_list, name='news_list'),
    path('news/new/', news_views.news_edit, name='news_new'),
    path('news/<int:post_id>/', news_views.news_detail, name='news_detail'),
    path('news/<int:post_id>/edit/', news_views.news_edit, name='news_edit'),
    path('news/<int:post_id>/like/', news_views.news_like, name='news_like'),
    path('news/<int:post_id>/comment/', news_views.news_comment, name='news_comment'),
    path('news/comment/<int:comment_id>/delete/', news_views.news_comment_delete, name='news_comment_delete'),
    path('news/<int:post_id>/img/<int:ver>.webp', news_views.news_image, name='news_image'),
    path('tasks/<int:task_id>/ai-hint/', aihint_views.task_ai_hint, name='task_ai_hint'),
    path('teacher/ai-status/', aihint_views.ai_status, name='ai_status'),
]
